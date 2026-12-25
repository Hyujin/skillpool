# Controlled rollout and recovery for Stage 11

**Historical 028 rehearsal only.** The [local development database](STAGE11_DEVELOPMENT.md) has already been upgraded through 033. Do not replay these scripts on that database. The commands below document the previous recovery rehearsal and assume the original 028 snapshot.

## Preconditions

Stop the API, UI, job runners and every other writer through their normal service controls. Disable automatic restarts, block new application connections throughout the window and verify no other clients are connected. Keep the previous application version. Confirm the existing container ID, PostgreSQL 17 image, volume, free space, database owner portal_user and maintenance access. Do not run the launcher or recreate the container. Freeze scripts from the reviewed tree and compare against the approved steps.log. Rehearse again if data, scripts or application change. Stop on a mismatch or nonzero exit.

## Backup and isolated verification

The completed offline rehearsal used a read-only mount and a private copy. For an unchanged, cleanly stopped volume the following reproduces that method. Confirm the volume already exists, there are no running users, no external tablespaces and pg_controldata reports shut down. Use unused names and a new evidence directory. Keep database copies and credentials private.

~~~powershell
$ErrorActionPreference='Stop'
function Assert-GateCommand { if ($LASTEXITCODE -ne 0) { throw "Gate command failed $LASTEXITCODE" } }
$stamp=[datetime]::UtcNow.ToString('yyyyMMddTHHmmssZ')
$dir="logs/phase34/$stamp"
New-Item -ItemType Directory -Path $dir | Out-Null
$file="backups/hr-rollout/teyvatcore-pre029-$stamp.dump"
if(Test-Path $file){throw 'Archive already exists'}
$image=docker inspect -f '{{.Image}}' teyvatcore_db
Assert-GateCommand
docker volume inspect teyvatcore_postgres_data
Assert-GateCommand
$users=docker ps -q --filter volume=teyvatcore_postgres_data
Assert-GateCommand
if($users){throw 'Source volume in use'}
$mount='type=volume,src=teyvatcore_postgres_data,dst=/source,readonly,volume-nocopy'
docker run --rm --network none --mount $mount $image pg_controldata /source
Assert-GateCommand
# Pause and confirm clean shutdown before copying.
$src="sp-source-$stamp"
$check="sp-check-$stamp"
docker run --rm -d --network none --name $src --mount $mount --tmpfs /var/lib/postgresql/data:rw,size=512m $image sh -ec 'cp -a /source/. /var/lib/postgresql/data/; exec docker-entrypoint.sh postgres -c default_transaction_read_only=on'
Assert-GateCommand
function Wait-GateDatabase($container,$database) {
  foreach($i in 1..60){
    Start-Sleep 1
    docker exec $container pg_isready -q -h 127.0.0.1 -U portal_user -d $database
    if(!$LASTEXITCODE){return}
  }
  throw 'Database unavailable'
}
Wait-GateDatabase $src teyvatcore
docker exec $src pg_dump -U portal_user -Fc -f /tmp/gate.dump teyvatcore
Assert-GateCommand
docker cp "${src}:/tmp/gate.dump" $file
Assert-GateCommand
$hash=(Get-FileHash $file -Algorithm SHA256).Hash
$sourceHash=docker exec $src sha256sum /tmp/gate.dump
Assert-GateCommand
if($hash -ne $sourceHash.Split(' ')[0]){throw 'Backup hash mismatch'}
$hash | Set-Content "$dir/verified.sha256"
docker run --rm -d --network none --name $check -e POSTGRES_USER=portal_user -e POSTGRES_DB=gate -e POSTGRES_PASSWORD=$(New-Guid) --tmpfs /var/lib/postgresql/data:rw,size=1536m $image
Assert-GateCommand
Wait-GateDatabase $check gate
docker cp $file "${check}:/tmp/gate.dump"
Assert-GateCommand
docker exec $check pg_restore -1 --exit-on-error -U portal_user -d gate /tmp/gate.dump
Assert-GateCommand
function Read-GateRows($container,$database){
  $rows=Get-Content -Raw docs/stage11_fingerprint.sql | docker exec -i $container psql -XqAt -v ON_ERROR_STOP=1 -U portal_user -d $database
  Assert-GateCommand
  if(!$rows){throw 'Empty inventory'}
  return $rows
}
$original=Read-GateRows $src teyvatcore
$original | Set-Content "$dir/original.log"
if(Compare-Object $original (Read-GateRows $check gate)){throw 'Restore differs'}
~~~

Confirm the schema, owner, constraints, database locale and pre-029 baseline. Use the current rehearsal evidence as a reference. Secure the new archive and its checksum independently. The verified archive from this run and its checksum are in the gate report. Never substitute a dated archive without validating the freeze point.

## Migration commands

Each script has its own transaction. Execute once per database. The helper compares every previous fingerprint, preserves the ordered filenames and uses the same SQL on the rehearsal and rollout targets.

~~~powershell
$files=@('029_hr_classification_corrections.sql','030_hr_reporting_assignments.sql','031_employment_access.sql','032_hr_classification_transitions.sql','033_hr_reporting_corrections.sql')
function Invoke-GateSequence($container,$database){
  $before=Read-GateRows $container $database
  if(Compare-Object $original $before){throw 'Source drift'}
  foreach($name in $files){
    $path="backend/migrations/$name"
    $sha=(Get-FileHash $path).Hash
    if(!(Select-String -SimpleMatch "$name $sha" logs/phase34/steps.log -Quiet)){throw "Unreviewed $name"}
    docker cp $path "${container}:/tmp/$name"
    Assert-GateCommand
    docker exec $container psql -X -v ON_ERROR_STOP=1 -U portal_user -d $database -f "/tmp/$name"
    Assert-GateCommand
    $after=Read-GateRows $container $database
    $after | Set-Content "$dir/$container-$name.log"
    if($before | Where-Object {$_ -notin $after}){throw "Changed rows after $name"}
    $before=$after
  }
  Get-Content -Raw docs/stage11_release_checks.sql | docker exec -i $container psql -XqAt -v ON_ERROR_STOP=1 -U portal_user -d $database | Tee-Object "$dir/$container-checks.log"
  Assert-GateCommand
}
Invoke-GateSequence $check gate
~~~

Stop here for review. Require zero data differences, zero unexpected constraint or graph violations, correct coverage per department, reviewed exclusions, independent HR reviewers, working administrator, no unexplained profile errors and passing migrated-copy application checks. Resolve the policy on staffing exceptions. Review every output manually. The SQL reports counts and does not itself authorize rollout. Keep all writers offline. Record the disposable results before stopping only those two containers.

~~~powershell
docker stop $src $check
Assert-GateCommand
~~~

### Protected commands requiring separate authorization

~~~powershell
docker start teyvatcore_db
Assert-GateCommand
Wait-GateDatabase teyvatcore_db teyvatcore
$clients=docker exec teyvatcore_db psql -XAt -U portal_user -d teyvatcore -c "SELECT count(*) FROM pg_stat_activity WHERE datname=current_database() AND pid<>pg_backend_pid() AND backend_type='client backend'"
Assert-GateCommand
if($clients -ne '0'){throw 'Client sessions present'}
Invoke-GateSequence teyvatcore_db teyvatcore
if(Compare-Object (Get-Content "$dir/$check-033_hr_reporting_corrections.sql.log") (Read-GateRows teyvatcore_db teyvatcore)){throw 'Final rehearsal mismatch'}
~~~

Compare release checks against the approved rehearsal. Start the reviewed application under restricted maintenance access. Verify login, JWT renewal, employee record, scoped HR, independent reviewer, administrator access, manager staffing and PPR reads with approved test identities. Allow normal traffic only after sign-off. Retain the backup and all logs.

## Failure and recovery

Stop on errors, lock timeout, changed fingerprints, unexpected access loss, failed smoke tests or uncertain commit status. Keep writers fenced. An aborted first transaction with verified unchanged schema and fingerprints needs no restore. Earlier successful files remain committed after a later failure. No supported individual down migration exists. Do not replay committed files. Restore the entire verified pre-window database into a new name and keep the failed database intact. If writes resumed, first reconcile the delta and obtain a separate data-loss decision.

The commands below assume the original shell variables or their recorded window equivalents, a trusted checksum and the same role and cluster. Reconfirm no active clients on either database before cutover. Never use --clean.

~~~powershell
$expected=(Get-Content "$dir/verified.sha256").Trim()
if((Get-FileHash $file).Hash -ne $expected){throw 'Wrong recovery archive'}
$recovery="sp_restore_$stamp".ToLowerInvariant()
$failed="sp_failed_$stamp".ToLowerInvariant()
docker cp $file "teyvatcore_db:/tmp/$recovery.dump"
Assert-GateCommand
docker exec teyvatcore_db createdb -T template0 -U portal_user $recovery
Assert-GateCommand
docker exec teyvatcore_db pg_restore -1 --exit-on-error -U portal_user -d $recovery "/tmp/$recovery.dump"
Assert-GateCommand
if(Compare-Object (Get-Content "$dir/original.log") (Read-GateRows teyvatcore_db $recovery)){throw 'Recovery differs'}
# Verify 028 schema, permissions, foreign keys and previous-version smoke checks before switching.
docker exec teyvatcore_db psql -X -v ON_ERROR_STOP=1 -U portal_user -d postgres -c "BEGIN; ALTER DATABASE teyvatcore RENAME TO $failed; ALTER DATABASE $recovery RENAME TO teyvatcore; COMMIT;"
Assert-GateCommand
if(Compare-Object (Get-Content "$dir/original.log") (Read-GateRows teyvatcore_db teyvatcore)){throw 'Cutover mismatch'}
~~~

Recheck the previous application under maintenance access before reopening. The restore into an isolated database was verified. Protected cutover and external backup retention were not executed.
