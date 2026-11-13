/**
 * Module: CertificationsOverview.tsx
 * Project: TeyvatCore
 * Description: Display and add authenticated employee certifications.
 * Revision History:
 *   2026-11-11 | Initial creation | Connect certifications to FastAPI
 *   2026-11-11 | Enhancement | Add certification modal and POST integration
 */

import { useEffect, useState, type FormEvent } from "react";
import { authFetch } from "../api/authFetch";

// [START] CERTUI-001: Define certification response
interface Certification {
  id: number;
  employee_id: number;
  title: string;
  issuing_organization: string;
  issue_date: string;
  expiration_date: string | null;
  credential_id: string | null;
  credential_url: string | null;
  created_at: string;
}
// [END] CERTUI-001

function CertificationsOverview() {
  // [START] CERTUI-002: Manage certifications state
  const [certifications, setCertifications] = useState<Certification[]>([]);

    // [START] CERTUI-015: Certification pagination
  const CERTIFICATIONS_BATCH_SIZE = 3;

  const [visibleCount, setVisibleCount] = useState(CERTIFICATIONS_BATCH_SIZE);

  const visibleCertifications = certifications.slice(0, visibleCount);

  const hasMoreCertifications = visibleCount < certifications.length;
  // [END] CERTUI-015

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // [END] CERTUI-002

  // [START] CERTUI-012: Manage Delete Certification state
  const [deletingCertification, setDeletingCertification] =
    useState<Certification | null>(null);

  const [isDeleting, setIsDeleting] = useState(false);
  // [END] CERTUI-012

  // [START] CERTUI-005: Manage Add Certification modal and form
  const [isAddOpen, setIsAddOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const [title, setTitle] = useState("");
  const [issuingOrganization, setIssuingOrganization] = useState("");
  const [issueDate, setIssueDate] = useState("");
  const [expirationDate, setExpirationDate] = useState("");
  const [credentialId, setCredentialId] = useState("");
  const [credentialUrl, setCredentialUrl] = useState("");

  // [START] CERTUI-008: Manage Edit Certification state
  const [editingCertification, setEditingCertification] =
    useState<Certification | null>(null);

  function openEditCertification(certification: Certification) {
    setError(null);
    setMessage(null);

    setTitle(certification.title);
    setIssuingOrganization(certification.issuing_organization);
    setIssueDate(certification.issue_date);
    setExpirationDate(certification.expiration_date ?? "");
    setCredentialId(certification.credential_id ?? "");
    setCredentialUrl(certification.credential_url ?? "");

    setEditingCertification(certification);
  }
  // [END] CERTUI-008

  function resetForm() {
    setTitle("");
    setIssuingOrganization("");
    setIssueDate("");
    setExpirationDate("");
    setCredentialId("");
    setCredentialUrl("");
  }

  function closeAddModal() {
    if (saving) return;
    setIsAddOpen(false);
    setError(null);
  }
  // [END] CERTUI-005

  // [START] CERTUI-003: Fetch employee certifications
  useEffect(() => {
    const controller = new AbortController();

    async function loadCertifications() {
      try {
        const response = await authFetch("/certifications/me", {
          signal: controller.signal,
        });

        if (!response.ok) {
          throw new Error("Unable to load certifications.");
        }

        const data: Certification[] = await response.json();

        if (!controller.signal.aborted) {
          setCertifications(data);
          setError(null);
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setError(
            err instanceof Error
              ? err.message
              : "An unexpected error occurred.",
          );
        }
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }

    loadCertifications();
    return () => controller.abort();
  }, []);
  // [END] CERTUI-003

  // [START] CERTUI-006: Create employee certification
  async function handleAddCertification(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (saving) return;

    setError(null);
    setMessage(null);

    if (!title.trim() || !issuingOrganization.trim() || !issueDate) {
      setError("Please complete all required fields.");
      return;
    }

    if (expirationDate && expirationDate < issueDate) {
      setError("Expiration date cannot be earlier than issue date.");
      return;
    }

    setSaving(true);

    try {
      const response = await authFetch("/certifications/me", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          title: title.trim(),
          issuing_organization: issuingOrganization.trim(),
          issue_date: issueDate,
          expiration_date: expirationDate || null,
          credential_id: credentialId.trim() || null,
          credential_url: credentialUrl.trim() || null,
        }),
      });

      if (!response.ok) {
        if (response.status === 422) {
          throw new Error(
            "Invalid certification details. Please check your entries.",
          );
        }

        throw new Error(
          `Unable to add certification (HTTP ${response.status}).`,
        );
      }

      const newCertification: Certification = await response.json();

      setCertifications((previous) =>
        [newCertification, ...previous].sort(
          (a, b) => b.issue_date.localeCompare(a.issue_date) || b.id - a.id,
        ),
      );

      setMessage(`${newCertification.title} added successfully.`);
      resetForm();
      setIsAddOpen(false);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "An unexpected error occurred.",
      );
    } finally {
      setSaving(false);
    }
  }
  // [END] CERTUI-006

  // [START] CERTUI-011: Update employee certification
  async function handleEditCertification(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!editingCertification || saving) return;

    setError(null);
    setMessage(null);

    if (!title.trim() || !issuingOrganization.trim() || !issueDate) {
      setError("Please complete all required fields.");
      return;
    }

    if (expirationDate && expirationDate < issueDate) {
      setError("Expiration date cannot be earlier than issue date.");
      return;
    }

    setSaving(true);

    try {
      const response = await authFetch(
        `/certifications/me/${editingCertification.id}`,
        {
          method: "PATCH",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            title: title.trim(),
            issuing_organization: issuingOrganization.trim(),
            issue_date: issueDate,
            expiration_date: expirationDate || null,
            credential_id: credentialId.trim() || null,
            credential_url: credentialUrl.trim() || null,
          }),
        },
      );

      if (!response.ok) {
        throw new Error(
          `Unable to update certification (HTTP ${response.status}).`,
        );
      }

      const updated: Certification = await response.json();

      setCertifications((previous) =>
        previous
          .map((certification) =>
            certification.id === updated.id ? updated : certification,
          )
          .sort(
            (a, b) => b.issue_date.localeCompare(a.issue_date) || b.id - a.id,
          ),
      );

      setMessage(`${updated.title} updated successfully.`);
      setEditingCertification(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "An unexpected error occurred.",
      );
    } finally {
      setSaving(false);
    }
  }
  // [END] CERTUI-011

  // [START] CERTUI-014: Delete employee certification
  async function handleDeleteCertification() {
    if (!deletingCertification || isDeleting || saving) return;

    const certificationToDelete = deletingCertification;

    setIsDeleting(true);
    setError(null);
    setMessage(null);

    try {
      const response = await authFetch(
        `/certifications/me/${certificationToDelete.id}`,
        {
          method: "DELETE",
        },
      );

      if (!response.ok) {
        if (response.status === 404) {
          throw new Error("Certification not found.");
        }

        throw new Error(
          `Unable to delete certification (HTTP ${response.status}).`,
        );
      }

      setCertifications((previous) =>
        previous.filter(
          (certification) => certification.id !== certificationToDelete.id,
        ),
      );

      setMessage(`${certificationToDelete.title} deleted successfully.`);

      setDeletingCertification(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "An unexpected error occurred.",
      );
    } finally {
      setIsDeleting(false);
    }
  }
  // [END] CERTUI-014

  // [START] CERTUI-004: Render certifications panel
  return (
    <article className="dashboard-panel">
      <div className="skills-panel-header">
        <h3>Certifications</h3>

        <button
          type="button"
          className="skills-add-button"
          disabled={loading || saving}
          onClick={() => {
            resetForm();
            setError(null);
            setMessage(null);
            setIsAddOpen(true);
          }}
        >
          + Add Certification
        </button>
      </div>

      {message && (
        <p role="status" className="skills-message skills-message-success">
          {message}
        </p>
      )}

      {!isAddOpen && error && (
        <p role="alert" className="skills-message skills-message-error">
          {error}
        </p>
      )}

      {loading ? (
        <p>Loading certifications...</p>
      ) : certifications.length === 0 ? (
        <div className="dashboard-empty-state">
          <div className="dashboard-empty-icon" aria-hidden="true">
            ◇
          </div>
          <h4>No certifications yet</h4>
          <p>
            Your professional certifications and credentials will appear here.
          </p>
        </div>
      ) : (
        <>
          <ul className="skills-list"></ul>      
        <ul className="skills-list">
          {visibleCertifications.map((certification) => (
            <li key={certification.id}>
              {/* [START] CERTUI-009: Open Edit Certification modal */}

              {/* [START] CERTUI-009: Certification action buttons */}
              <div className="skills-item-header">
                <strong>{certification.title}</strong>

                <div className="skills-item-actions">
                  <button
                    type="button"
                    className="skills-edit-button"
                    disabled={saving || isDeleting}
                    onClick={() => openEditCertification(certification)}
                  >
                    Edit
                  </button>

                  <button
                    type="button"
                    className="skills-delete-button"
                    disabled={saving || isDeleting}
                    onClick={() => {
                      setError(null);
                      setMessage(null);
                      setDeletingCertification(certification);
                    }}
                  >
                    Delete
                  </button>
                </div>
              </div>
              {/* [END] CERTUI-009 */}

              {/* [END] CERTUI-009 */}

              <p>
                {certification.issuing_organization} · Issued{" "}
                {certification.issue_date}
              </p>

              {certification.expiration_date && (
                <p>Expires: {certification.expiration_date}</p>
              )}

              {certification.credential_id && (
                <p>Credential ID: {certification.credential_id}</p>
              )}

              {certification.credential_url &&
                /^https?:\/\//i.test(certification.credential_url) && (
                  <p>
                    <a
                      href={certification.credential_url}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      View Credential
                    </a>
                  </p>
                )}
            </li>

          ))}
        </ul>

        {/* [START] CERTUI-016: Certification pagination controls */}
        {certifications.length > CERTIFICATIONS_BATCH_SIZE && (
          <div className="skills-bottom-actions">
            <div className="skills-pagination-actions">
              {hasMoreCertifications ? (
                <button
                  type="button"
                  onClick={() =>
                    setVisibleCount((count) =>
                      Math.min(
                        count + CERTIFICATIONS_BATCH_SIZE,
                        certifications.length
                      )
                    )
                  }
                >
                  Load More
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() =>
                    setVisibleCount(CERTIFICATIONS_BATCH_SIZE)
                  }
                >
                  Show Less
                </button>
              )}
            </div>

            {visibleCount > CERTIFICATIONS_BATCH_SIZE && (
              <button
                type="button"
                className="skills-expand-button"
                onClick={() =>
                  setVisibleCount(CERTIFICATIONS_BATCH_SIZE)
                }
              >
                Collapse
              </button>
            )}
          </div>
        )}
        {/* [END] CERTUI-016 */}
      </>
      )}


      {/* [START] CERTUI-007: Add Certification modal */}
      {isAddOpen && (
        <div
          className="skills-modal-overlay"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget) {
              closeAddModal();
            }
          }}
        >
          <div
            className="skills-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="add-certification-title"
          >
            <div className="skills-modal-header">
              <h3 id="add-certification-title">Add Certification</h3>

              <button
                type="button"
                className="skills-modal-close"
                aria-label="Close Add Certification"
                disabled={saving}
                onClick={closeAddModal}
              >
                ×
              </button>
            </div>

            <p className="skills-description">
              Add a professional certification to your employee profile.
            </p>

            {error && (
              <p role="alert" className="skills-message skills-message-error">
                {error}
              </p>
            )}

            <form className="skills-form" onSubmit={handleAddCertification}>
              <div className="skills-field">
                <label htmlFor="cert-title">Certification Title *</label>
                <input
                  id="cert-title"
                  type="text"
                  maxLength={200}
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                  required
                />
              </div>

              <div className="skills-field">
                <label htmlFor="cert-issuer">Issuing Organization *</label>
                <input
                  id="cert-issuer"
                  type="text"
                  maxLength={150}
                  value={issuingOrganization}
                  onChange={(event) =>
                    setIssuingOrganization(event.target.value)
                  }
                  required
                />
              </div>

              <div className="skills-field-row">
                <div className="skills-field">
                  <label htmlFor="cert-issue-date">Issue Date *</label>
                  <input
                    id="cert-issue-date"
                    type="date"
                    value={issueDate}
                    onChange={(event) => setIssueDate(event.target.value)}
                    required
                  />
                </div>

                <div className="skills-field">
                  <label htmlFor="cert-expiration-date">Expiration Date</label>
                  <input
                    id="cert-expiration-date"
                    type="date"
                    min={issueDate || undefined}
                    value={expirationDate}
                    onChange={(event) => setExpirationDate(event.target.value)}
                  />
                </div>
              </div>

              <div className="skills-field">
                <label htmlFor="cert-credential-id">Credential ID</label>
                <input
                  id="cert-credential-id"
                  type="text"
                  maxLength={255}
                  value={credentialId}
                  onChange={(event) => setCredentialId(event.target.value)}
                />
              </div>

              <div className="skills-field">
                <label htmlFor="cert-credential-url">Credential URL</label>
                <input
                  id="cert-credential-url"
                  type="url"
                  maxLength={500}
                  placeholder="https://example.com/verify"
                  value={credentialUrl}
                  onChange={(event) => setCredentialUrl(event.target.value)}
                />
              </div>

              <div className="skills-modal-actions">
                <button
                  type="button"
                  className="skills-cancel-button"
                  disabled={saving}
                  onClick={closeAddModal}
                >
                  Cancel
                </button>

                <button
                  type="submit"
                  className="skills-submit"
                  disabled={saving}
                >
                  {saving ? "Saving..." : "Save Changes"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      {/* [END] CERTUI-007 */}

      {/* [START] CERTUI-010: Edit Certification modal */}
      {editingCertification && (
        <div
          className="skills-modal-overlay"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !saving) {
              setEditingCertification(null);
              setError(null);
            }
          }}
        >
          <div
            className="skills-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="edit-certification-title"
          >
            <div className="skills-modal-header">
              <h3 id="edit-certification-title">Edit Certification</h3>

              <button
                type="button"
                className="skills-modal-close"
                aria-label="Close Edit Certification"
                disabled={saving}
                onClick={() => {
                  setEditingCertification(null);
                  setError(null);
                }}
              >
                ×
              </button>
            </div>

            <p className="skills-description">
              Update your certification details.
            </p>

            {error && (
              <p role="alert" className="skills-message skills-message-error">
                {error}
              </p>
            )}

            <form className="skills-form" onSubmit={handleEditCertification}>
              <div className="skills-field">
                <label htmlFor="edit-cert-title">Certification Title *</label>
                <input
                  id="edit-cert-title"
                  type="text"
                  maxLength={200}
                  value={title}
                  onChange={(event) => setTitle(event.target.value)}
                  required
                />
              </div>

              <div className="skills-field">
                <label htmlFor="edit-cert-issuer">Issuing Organization *</label>
                <input
                  id="edit-cert-issuer"
                  type="text"
                  maxLength={150}
                  value={issuingOrganization}
                  onChange={(event) =>
                    setIssuingOrganization(event.target.value)
                  }
                  required
                />
              </div>

              <div className="skills-field-row">
                <div className="skills-field">
                  <label htmlFor="edit-cert-issue-date">Issue Date *</label>
                  <input
                    id="edit-cert-issue-date"
                    type="date"
                    value={issueDate}
                    onChange={(event) => setIssueDate(event.target.value)}
                    required
                  />
                </div>

                <div className="skills-field">
                  <label htmlFor="edit-cert-expiration-date">
                    Expiration Date
                  </label>
                  <input
                    id="edit-cert-expiration-date"
                    type="date"
                    min={issueDate || undefined}
                    value={expirationDate}
                    onChange={(event) => setExpirationDate(event.target.value)}
                  />
                </div>
              </div>

              <div className="skills-field">
                <label htmlFor="edit-cert-credential-id">Credential ID</label>
                <input
                  id="edit-cert-credential-id"
                  type="text"
                  maxLength={255}
                  value={credentialId}
                  onChange={(event) => setCredentialId(event.target.value)}
                />
              </div>

              <div className="skills-field">
                <label htmlFor="edit-cert-credential-url">Credential URL</label>
                <input
                  id="edit-cert-credential-url"
                  type="url"
                  maxLength={500}
                  value={credentialUrl}
                  onChange={(event) => setCredentialUrl(event.target.value)}
                />
              </div>

              <div className="skills-modal-actions">
                <button
                  type="button"
                  className="skills-cancel-button"
                  disabled={saving}
                  onClick={() => {
                    setEditingCertification(null);
                    setError(null);
                  }}
                >
                  Cancel
                </button>

                <button
                  type="submit"
                  className="skills-submit"
                  disabled={saving}
                >
                  {saving ? "Saving..." : "Save Changes"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      {/* [END] CERTUI-010 */}

      {/* [START] CERTUI-013: Delete Certification confirmation modal */}
      {deletingCertification && (
        <div
          className="skills-modal-overlay"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !isDeleting) {
              setDeletingCertification(null);
              setError(null);
            }
          }}
        >
          <div
            className="skills-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="delete-certification-title"
          >
            <div className="skills-modal-header">
              <h3 id="delete-certification-title">Delete Certification</h3>

              <button
                type="button"
                className="skills-modal-close"
                disabled={isDeleting}
                onClick={() => setDeletingCertification(null)}
                aria-label="Close Delete Certification"
              >
                ×
              </button>
            </div>

            <p>
              Are you sure you want to delete{" "}
              <strong>{deletingCertification.title}</strong>? This action cannot
              be undone.
            </p>

            <div className="skills-modal-actions">
              <button
                type="button"
                className="skills-cancel-button"
                disabled={isDeleting}
                onClick={() => setDeletingCertification(null)}
              >
                Cancel
              </button>

              <button
                type="button"
                className="skills-delete-button"
                disabled={isDeleting}
                onClick={handleDeleteCertification}
              >
                {isDeleting ? "Deleting..." : "Confirm Delete"}
              </button>
            </div>
          </div>
        </div>
      )}
      {/* [END] CERTUI-013 */}
    </article>
  );
  // [END] CERTUI-004
}

export default CertificationsOverview;
