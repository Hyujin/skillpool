/**
 * Module: SkillsOverview.tsx
 * Project: TeyvatCore
 * Description: Display and register authenticated employee skills.
 * Revision History:
 *   2026-11-10 | Initial creation | Skills overview placeholder | Eugene Cortes
 *   2026-11-10 | Enhancement | Connect skills panel to FastAPI | Eugene Cortes
 *   2026-11-10 | Enhancement | Add employee skill registration form | Eugene Cortes
 */

import { useEffect, useState, type FormEvent } from "react";

const API_BASE_URL = "http://127.0.0.1:8000";
const TOKEN_KEY = "teyvatcore_access_token";

// [START] SKILL-002: Define skills data
interface EmployeeSkill {
  id: number;
  skill_id: number;
  name: string;
  category: string;
  proficiency: string;
  years_experience: number;
}

interface CatalogSkill {
  id: number;
  name: string;
  category: string;
}
// [END] SKILL-002

function SkillsOverview() {
  // [START] SKILL-013: Manage Delete Skill confirmation
  const [deletingSkill, setDeletingSkill] = useState<EmployeeSkill | null>(
    null,
  );

  const [isDeleting, setIsDeleting] = useState(false);
  // [END] SKILL-013

  // [START] SKILL-003: Manage employee skills state
  const [skills, setSkills] = useState<EmployeeSkill[]>([]);
  const [catalog, setCatalog] = useState<CatalogSkill[]>([]);

  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  // [START] SKILL-008: Control Add Skill modal
  const [isAddSkillOpen, setIsAddSkillOpen] = useState(false);
  // [END] SKILL-008

  // [START] SKILL-009: Manage Edit Skill modal
  const [editingSkill, setEditingSkill] = useState<EmployeeSkill | null>(null);

  const [editProficiency, setEditProficiency] = useState("Beginner");

  const [editYearsExperience, setEditYearsExperience] = useState("0");
  // [END] SKILL-009

  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<string | null>(null);

  // Form fields
  const [selectedSkillId, setSelectedSkillId] = useState("");
  const [proficiency, setProficiency] = useState("Beginner");
  const [yearsExperience, setYearsExperience] = useState("0");
  // [END] SKILL-003

  // [START] SKILL-004: Fetch employee skills and catalog
  useEffect(() => {
    const controller = new AbortController();

    async function loadSkills() {
      const token = sessionStorage.getItem(TOKEN_KEY);

      if (!token) {
        setError("Please log in to view your skills.");
        setLoading(false);
        return;
      }

      try {
        const headers = {
          Authorization: `Bearer ${token}`,
        };

        const [mySkillsResponse, catalogResponse] = await Promise.all([
          fetch(`${API_BASE_URL}/skills/me`, {
            headers,
            signal: controller.signal,
          }),
          fetch(`${API_BASE_URL}/skills`, {
            headers,
            signal: controller.signal,
          }),
        ]);

        if (mySkillsResponse.status === 401 || catalogResponse.status === 401) {
          throw new Error("Your session has expired. Please log in again.");
        }

        if (!mySkillsResponse.ok || !catalogResponse.ok) {
          throw new Error("Unable to load skills data.");
        }

        const mySkills: EmployeeSkill[] = await mySkillsResponse.json();

        const catalogSkills: CatalogSkill[] = await catalogResponse.json();

        if (controller.signal.aborted) return;

        setSkills(mySkills);
        setCatalog(catalogSkills);
        setError(null);
      } catch (err) {
        if (controller.signal.aborted) return;

        setError(
          err instanceof Error ? err.message : "An unexpected error occurred.",
        );
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }

    loadSkills();

    return () => controller.abort();
  }, []);
  // [END] SKILL-004

  // [START] SKILL-005: Register employee skill
  async function handleAddSkill(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    setError(null);
    setMessage(null);

    const token = sessionStorage.getItem(TOKEN_KEY);

    if (!token) {
      setError("Please log in again.");
      return;
    }

    const skillId = Number(selectedSkillId);
    const experience = Number(yearsExperience);

    if (!skillId || yearsExperience.trim() === "") {
      setError("Please select a skill and enter your experience.");
      return;
    }

    if (!Number.isFinite(experience) || experience < 0 || experience > 999.9) {
      setError("Experience must be between 0 and 999.9 years.");
      return;
    }

    setSaving(true);

    try {
      const response = await fetch(`${API_BASE_URL}/skills/me`, {
        method: "POST",
        headers: {
          Authorization: `Bearer ${token}`,
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          skill_id: skillId,
          proficiency,
          years_experience: experience,
        }),
      });

      if (!response.ok) {
        if (response.status === 401) {
          throw new Error("Your session has expired. Please log in again.");
        }

        if (response.status === 409) {
          throw new Error("This skill is already registered in your profile.");
        }

        throw new Error("Unable to add skill.");
      }

      const newSkill: EmployeeSkill = await response.json();

      setSkills((previous) => [...previous, newSkill]);
      setSelectedSkillId("");
      setProficiency("Beginner");
      setYearsExperience("0");

      setMessage(`${newSkill.name} added successfully.`);
      setIsAddSkillOpen(false);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "An unexpected error occurred.",
      );
    } finally {
      setSaving(false);
    }
  }
  // [END] SKILL-005

  // [START] SKILL-010: Edit an existing employee skill

  function openEditSkill(skill: EmployeeSkill) {
    setError(null);
    setMessage(null);

    setEditingSkill(skill);
    setEditProficiency(skill.proficiency);
    setEditYearsExperience(String(skill.years_experience));
  }

  async function handleEditSkill(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (!editingSkill || saving) return;

    const token = sessionStorage.getItem(TOKEN_KEY);

    if (!token) {
      setError("Please log in again.");
      return;
    }

    const experience = Number(editYearsExperience);

    if (
      editYearsExperience.trim() === "" ||
      !Number.isFinite(experience) ||
      experience < 0 ||
      experience > 999.9
    ) {
      setError("Experience must be between 0 and 999.9 years.");
      return;
    }

    setSaving(true);
    setError(null);
    setMessage(null);

    try {
      const response = await fetch(
        `${API_BASE_URL}/skills/me/${editingSkill.id}`,
        {
          method: "PATCH",
          headers: {
            Authorization: `Bearer ${token}`,
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            proficiency: editProficiency,
            years_experience: experience,
          }),
        },
      );

      if (!response.ok) {
        if (response.status === 401) {
          throw new Error("Your session has expired. Please log in again.");
        }

        if (response.status === 404) {
          throw new Error("Employee skill not found.");
        }

        throw new Error("Unable to update skill.");
      }

      const updatedSkill: EmployeeSkill = await response.json();

      setSkills((previous) =>
        previous.map((skill) =>
          skill.id === updatedSkill.id ? updatedSkill : skill,
        ),
      );

      setMessage(`${updatedSkill.name} updated successfully.`);
      setEditingSkill(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "An unexpected error occurred.",
      );
    } finally {
      setSaving(false);
    }
  }

  // [END] SKILL-010

  // [START] SKILL-014: Delete employee skill
  async function handleDeleteSkill() {
    if (!deletingSkill || isDeleting || saving) return;

    const token = sessionStorage.getItem(TOKEN_KEY);

    if (!token) {
      setError("Please log in again.");
      return;
    }

    const skillToDelete = deletingSkill;

    setIsDeleting(true);
    setError(null);
    setMessage(null);

    try {
      const response = await fetch(
        `${API_BASE_URL}/skills/me/${skillToDelete.id}`,
        {
          method: "DELETE",
          headers: {
            Authorization: `Bearer ${token}`,
          },
        },
      );

      if (!response.ok) {
        if (response.status === 401) {
          throw new Error("Your session has expired. Please log in again.");
        }

        if (response.status === 404) {
          throw new Error("Employee skill not found.");
        }

        throw new Error("Unable to delete skill.");
      }

      setSkills((previous) =>
        previous.filter((skill) => skill.id !== skillToDelete.id),
      );

      setMessage(`${skillToDelete.name} deleted successfully.`);

      setDeletingSkill(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "An unexpected error occurred.",
      );
    } finally {
      setIsDeleting(false);
    }
  }
  // [END] SKILL-014

  // [START] SKILL-006: Render skills and Add Skill modal
  const availableSkills = catalog.filter(
    (catalogSkill) =>
      !skills.some(
        (employeeSkill) => employeeSkill.skill_id === catalogSkill.id,
      ),
  );

  return (
    <article className="dashboard-panel">
      <div className="skills-panel-header">
        <h3>My Skills</h3>

        <button
          type="button"
          className="skills-add-button"
          disabled={loading || availableSkills.length === 0}
          onClick={() => {
            setError(null);
            setMessage(null);
            setIsAddSkillOpen(true);
          }}
        >
          + Add Skill
        </button>
      </div>

      {loading ? (
        <p>Loading your skills...</p>
      ) : (
        <>
          {error && (
            <p role="alert" className="skills-message skills-message-error">
              {error}
            </p>
          )}

          {message && (
            <p role="status" className="skills-message skills-message-success">
              {message}
            </p>
          )}

          {skills.length === 0 ? (
            <p>No skills registered yet.</p>
          ) : (
            <ul className="skills-list">
              {skills.map((skill) => (
                <li key={skill.id}>
                  <div className="skills-item-header">
                    <strong>{skill.name}</strong>

                    <div className="skills-item-actions">
                      <span className="skills-proficiency">
                        {skill.proficiency}
                      </span>

                      <div className="skills-item-actions">
                        <span className="skills-proficiency">
                          {skill.proficiency}
                        </span>

                        <button
                          type="button"
                          className="skills-edit-button"
                          onClick={() => openEditSkill(skill)}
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
                            setDeletingSkill(skill);
                          }}
                        >
                          Delete
                        </button>
                      </div>
                    </div>
                  </div>

                  <p>
                    {skill.category} · {skill.years_experience} years of
                    experience
                  </p>
                </li>
              ))}
            </ul>
          )}

          {isAddSkillOpen && (
            <div
              className="skills-modal-overlay"
              onMouseDown={(event) => {
                if (event.target === event.currentTarget && !saving) {
                  setIsAddSkillOpen(false);
                }
              }}
            >
              <div
                className="skills-modal"
                role="dialog"
                aria-modal="true"
                aria-labelledby="skills-modal-title"
              >
                <div className="skills-modal-header">
                  <h3 id="skills-modal-title">Add Skill</h3>

                  <button
                    type="button"
                    className="skills-modal-close"
                    aria-label="Close Add Skill"
                    disabled={saving}
                    onClick={() => setIsAddSkillOpen(false)}
                  >
                    ×
                  </button>
                </div>

                <p className="skills-description">
                  Add a technical skill to your employee profile.
                </p>

                <form className="skills-form" onSubmit={handleAddSkill}>
                  <div className="skills-field">
                    <label htmlFor="skill-select">Technical Skill</label>

                    <select
                      id="skill-select"
                      value={selectedSkillId}
                      onChange={(event) =>
                        setSelectedSkillId(event.target.value)
                      }
                      required
                    >
                      <option value="">Select a skill</option>

                      {availableSkills.map((skill) => (
                        <option key={skill.id} value={skill.id}>
                          {skill.name} — {skill.category}
                        </option>
                      ))}
                    </select>
                  </div>

                  <div className="skills-field-row">
                    <div className="skills-field">
                      <label htmlFor="skill-proficiency">Proficiency</label>

                      <select
                        id="skill-proficiency"
                        value={proficiency}
                        onChange={(event) => setProficiency(event.target.value)}
                      >
                        <option value="Beginner">Beginner</option>
                        <option value="Intermediate">Intermediate</option>
                        <option value="Advanced">Advanced</option>
                        <option value="Expert">Expert</option>
                      </select>
                    </div>

                    <div className="skills-field">
                      <label htmlFor="skill-experience">
                        Years of Experience
                      </label>

                      <input
                        id="skill-experience"
                        type="number"
                        min="0"
                        max="999.9"
                        step="0.1"
                        value={yearsExperience}
                        onChange={(event) =>
                          setYearsExperience(event.target.value)
                        }
                        required
                      />
                    </div>
                  </div>

                  <div className="skills-modal-actions">
                    <button
                      type="button"
                      className="skills-cancel-button"
                      disabled={saving}
                      onClick={() => setIsAddSkillOpen(false)}
                    >
                      Cancel
                    </button>

                    <button
                      type="submit"
                      className="skills-submit"
                      disabled={saving || !selectedSkillId}
                    >
                      {saving ? "Saving..." : "Save Skill"}
                    </button>
                  </div>
                </form>
              </div>
            </div>
          )}

          {/* [START] SKILL-011: Edit Skill modal */}
          {editingSkill && (
            <div
              className="skills-modal-overlay"
              onMouseDown={(event) => {
                if (event.target === event.currentTarget && !saving) {
                  setEditingSkill(null);
                }
              }}
            >
              <div
                className="skills-modal"
                role="dialog"
                aria-modal="true"
                aria-labelledby="edit-skill-modal-title"
              >
                <div className="skills-modal-header">
                  <h3 id="edit-skill-modal-title">Edit {editingSkill.name}</h3>

                  <button
                    type="button"
                    className="skills-modal-close"
                    aria-label="Close Edit Skill"
                    disabled={saving}
                    onClick={() => setEditingSkill(null)}
                  >
                    ×
                  </button>
                </div>

                <p className="skills-description">
                  Update your proficiency and years of experience.
                </p>

                {error && (
                  <p
                    role="alert"
                    className="skills-message skills-message-error"
                  >
                    {error}
                  </p>
                )}

                <form className="skills-form" onSubmit={handleEditSkill}>
                  <div className="skills-field">
                    <label htmlFor="edit-skill-proficiency">Proficiency</label>

                    <select
                      id="edit-skill-proficiency"
                      value={editProficiency}
                      onChange={(event) =>
                        setEditProficiency(event.target.value)
                      }
                    >
                      <option value="Beginner">Beginner</option>
                      <option value="Intermediate">Intermediate</option>
                      <option value="Advanced">Advanced</option>
                      <option value="Expert">Expert</option>
                    </select>
                  </div>

                  <div className="skills-field">
                    <label htmlFor="edit-skill-experience">
                      Years of Experience
                    </label>

                    <input
                      id="edit-skill-experience"
                      type="number"
                      min="0"
                      max="999.9"
                      step="0.1"
                      value={editYearsExperience}
                      onChange={(event) =>
                        setEditYearsExperience(event.target.value)
                      }
                      required
                    />
                  </div>

                  <div className="skills-modal-actions">
                    <button
                      type="button"
                      className="skills-cancel-button"
                      disabled={saving}
                      onClick={() => setEditingSkill(null)}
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
          {/* [END] SKILL-011 */}

          {/* [START] SKILL-015: Delete Skill confirmation modal */}
          {deletingSkill && (
            <div className="skills-modal-overlay">
              <div
                className="skills-modal skills-delete-modal"
                role="alertdialog"
                aria-modal="true"
                aria-labelledby="delete-skill-title"
                aria-describedby="delete-skill-description"
              >
                <div className="skills-modal-header">
                  <h3 id="delete-skill-title">Delete Skill</h3>
                  <button
                    type="button"
                    className="skills-modal-close"
                    aria-label="Close Delete Skill"
                    disabled={isDeleting}
                    onClick={() => setDeletingSkill(null)}
                  >
                    ×
                  </button>
                </div>

                <p id="delete-skill-description">
                  Are you sure you want to remove{" "}
                  <strong>{deletingSkill.name}</strong> from your skills
                  profile?
                </p>

                <p className="skills-delete-warning">
                  This will remove your registered proficiency and years of
                  experience for this skill.
                </p>

                {error && (
                  <p
                    role="alert"
                    className="skills-message skills-message-error"
                  >
                    {error}
                  </p>
                )}

                <div className="skills-modal-actions">
                  <button
                    type="button"
                    className="skills-cancel-button"
                    disabled={isDeleting}
                    onClick={() => setDeletingSkill(null)}
                  >
                    Cancel
                  </button>

                  <button
                    type="button"
                    className="skills-confirm-delete"
                    disabled={isDeleting}
                    onClick={handleDeleteSkill}
                  >
                    {isDeleting ? "Deleting..." : "Delete Skill"}
                  </button>
                </div>
              </div>
            </div>
          )}
          {/* [END] SKILL-015 */}
        </>
      )}
    </article>
  );
  // [END] SKILL-006
}

export default SkillsOverview;
