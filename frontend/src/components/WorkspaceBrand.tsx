import skillPoolIcon from "../assets/skillpool-icon.svg?no-inline";
import { APP_NAME } from "../appIdentity";

export default function WorkspaceBrand({ context }: { context: string }) {
  return <>
    <img className="workspace-brand-icon" src={skillPoolIcon} width={36} height={36} alt="" />
    <span className="workspace-brand-copy">
      {APP_NAME}
      <span className="workspace-brand-context">{context}</span>
    </span>
  </>;
}
