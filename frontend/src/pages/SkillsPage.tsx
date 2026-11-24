import { APP_NAME } from "../appIdentity";

import { useNavigate } from "react-router-dom";
import SkillsOverview from "../components/SkillsOverview";

// [START] SKILLPAGE-001: Full-page skills view
function SkillsPage() {
  const navigate = useNavigate();

  return (
    <main className="dashboard-page">
      <header className="dashboard-header">
        <h1>{APP_NAME}</h1>
        <button
          type="button"
          onClick={() => navigate("/dashboard")}
        >
          Back to Dashboard
        </button>
      </header>

      <section className="dashboard-content skills-full-page">
        <h2>My Skills</h2>
        <p>Manage your complete technical skills profile.</p>

        <SkillsOverview expanded />
      </section>
    </main>
  );
}
// [END] SKILLPAGE-001

export default SkillsPage;
