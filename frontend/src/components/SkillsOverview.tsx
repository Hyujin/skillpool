/**
 * Module: SkillsOverview.tsx
 * Project: SkillPool
 * Description: Display and register authenticated employee skills.
 * Revision History:
 *   2026-11-10 | Initial creation | Skills overview placeholder | Eugene Cortes
 *   2026-11-10 | Enhancement | Connect skills panel to FastAPI | Eugene Cortes
 *   2026-11-10 | Enhancement | Add employee skill registration form | Eugene Cortes
 *   2026-11-11 | Enhancement | Fixed years of experience proper display | Eugene Cortes

 */

import { useEffect, useState, type FormEvent } from "react";
import { authFetch } from "../api/authFetch";

import { getAccessToken } from "../appIdentity";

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

// [START] SKILL-020: Support expanded skills view
interface SkillsOverviewProps {
  expanded?: boolean;
}

function SkillsOverview({ expanded = false }: SkillsOverviewProps) {
  // [END] SKILL-020
  // [START] SKILL-013: Manage Delete Skill confirmation
  const [deletingSkill, setDeletingSkill] = useState<EmployeeSkill | null>(
    null,
  );

  const [isDeleting, setIsDeleting] = useState(false);
  // [END] SKILL-013

  // [START] SKILL-003: Manage employee skills state
  const [skills, setSkills] = useState<EmployeeSkill[]>([]);
  const [catalog, setCatalog] = useState<CatalogSkill[]>([]);

  // [START] SKILL-017: Dashboard skills progressive display
  const SKILLS_BATCH_SIZE = 3;
  const [visibleCount, setVisibleCount] = useState(SKILLS_BATCH_SIZE);
  // [END] SKILL-017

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

  // [START] SKILL-023: Technical skill type-ahead state
  const [skillSearch, setSkillSearch] = useState("");
  const [showSkillSuggestions, setShowSkillSuggestions] = useState(false);
  // [END] SKILL-023

  const [proficiency, setProficiency] = useState("Beginner");
  const [yearsExperience, setYearsExperience] = useState("0");
  // [END] SKILL-003

  // [START] SKILL-004: Fetch employee skills and catalog
  useEffect(() => {
    const controller = new AbortController();

    async function loadSkills() {
      try {
        const [mySkillsResponse, catalogResponse] = await Promise.all([
          authFetch("/skills/me", {
            signal: controller.signal,
          }),
          authFetch("/skills", {
            signal: controller.signal,
          }),
        ]);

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
  // [START] SKILL-016: Auto-dismiss success message
  useEffect(() => {
    if (!message) return;

    const timer = setTimeout(() => setMessage(null), 8000);

    return () => clearTimeout(timer);
  }, [message]);
  // [END] SKILL-016

  // [START] SKILL-005: Register employee skill
  async function handleAddSkill(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    setError(null);
    setMessage(null);

    const skillId = Number(selectedSkillId);
    const experience = Number(yearsExperience);

    if (!skillId || yearsExperience.trim() === "") {
      setError("Please select a skill and enter your experience.");
      return;
    }

    if (!Number.isFinite(experience) || experience < 0 || experience > 60) {
      setError("Experience must be between 0 and 60 years.");
      return;
    }

    setSaving(true);

    try {
      const response = await authFetch("/skills/me", {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          skill_id: skillId,
          proficiency,
          years_experience: experience,
        }),
      });

      if (!response.ok) {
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

    const experience = Number(editYearsExperience);

    if (
      editYearsExperience.trim() === "" ||
      !Number.isFinite(experience) ||
      experience < 0 ||
      experience > 60
    ) {
      setError("Experience must be between 0 and 60 years.");
      return;
    }

    setSaving(true);
    setError(null);
    setMessage(null);

    try {
      const response = await authFetch(`/skills/me/${editingSkill.id}`, {
        method: "PATCH",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          proficiency: editProficiency,
          years_experience: experience,
        }),
      });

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

    const token = getAccessToken();

    if (!token) {
      setError("Please log in again.");
      return;
    }

    const skillToDelete = deletingSkill;

    setIsDeleting(true);
    setError(null);
    setMessage(null);

    try {
      const response = await authFetch(`/skills/me/${skillToDelete.id}`, {
        method: "DELETE",
      });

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

  // [START] SKILL-024: Filter skill suggestions
  const filteredSkills = availableSkills.filter((skill) =>
    `${skill.name} ${skill.category}`
      .toLowerCase()
      .includes(skillSearch.trim().toLowerCase()),
  );
  // [END] SKILL-024

  // [START] SKILL-018: Calculate visible skills
  // [START] SKILL-021: Show all skills in expanded mode
  const visibleSkills = expanded ? skills : skills.slice(0, visibleCount);
  // [END] SKILL-021
  const hasMoreSkills = visibleCount < skills.length;
  // [END] SKILL-018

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
            setSelectedSkillId("");
            setSkillSearch("");
            setShowSkillSuggestions(false);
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
              {visibleSkills.map((skill) => (
                <li key={skill.id}>
                  <div className="skills-item-header">
                    <strong>{skill.name}</strong>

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

                  <p>
                    {skill.category} · {skill.years_experience}{" "}
                    {skill.years_experience === 1 ? "year" : "years"} of
                    experience
                  </p>
                </li>
              ))}
            </ul>
          )}
          <div className="skills-bottom-actions">
            {/* Existing Load More / Show Less buttons */}
            {/* [START] SKILL-019: Load More and Show Less */}
            {!expanded &&
              (hasMoreSkills || visibleCount > SKILLS_BATCH_SIZE) && (
                <div className="skills-pagination-actions">
                  {hasMoreSkills && (
                    <button
                      type="button"
                      onClick={() =>
                        setVisibleCount((count) =>
                          Math.min(count + SKILLS_BATCH_SIZE, skills.length),
                        )
                      }
                    >
                      Load More
                    </button>
                  )}

                  {visibleCount > SKILLS_BATCH_SIZE && (
                    <button
                      type="button"
                      onClick={() => setVisibleCount(SKILLS_BATCH_SIZE)}
                    >
                      Show Less
                    </button>
                  )}
                </div>
              )}

            {/* [START] SKILL-023: Collapse skills list */}
            {!expanded && visibleCount > SKILLS_BATCH_SIZE && (
              <button
                type="button"
                className="skills-expand-button"
                onClick={() => setVisibleCount(SKILLS_BATCH_SIZE)}
              >
                Collapse
              </button>
            )}
            {/* [END] SKILL-023 */}

            {/* [END] SKILL-019 */}
            {/* Existing Expand View button */}
          </div>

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

                    {/* [START] SKILL-025: Searchable technical skill selection */}
                    <div className="skills-field">
                      <div style={{ position: "relative" }}>
                        <input
                          id="skill-select"
                          type="text"
                          autoComplete="off"
                          placeholder="Search technical skills..."
                          value={skillSearch}
                          onFocus={() => setShowSkillSuggestions(true)}
                          onChange={(event) => {
                            setSkillSearch(event.target.value);
                            setSelectedSkillId("");
                            setShowSkillSuggestions(true);
                          }}
                          onBlur={() => setShowSkillSuggestions(false)}
                          required
                        />

                        {showSkillSuggestions && (
                          <div
                            style={{
                              position: "absolute",
                              top: "100%",
                              left: 0,
                              right: 0,
                              zIndex: 20,
                              maxHeight: "220px",
                              overflowY: "auto",
                              background: "var(--surface)",
                              color: "var(--text)",
                              border: "1px solid var(--border-control)",
                              borderRadius: "8px",
                              boxShadow: "0 6px 18px var(--shadow)",
                            }}
                          >
                            {filteredSkills.length > 0 ? (
                              filteredSkills.map((skill) => (
                                <button
                                  key={skill.id}
                                  type="button"
                                  onMouseDown={(event) =>
                                    event.preventDefault()
                                  }
                                  onClick={() => {
                                    setSelectedSkillId(String(skill.id));
                                    setSkillSearch(skill.name);
                                    setShowSkillSuggestions(false);
                                  }}
                                  style={{
                                    display: "block",
                                    width: "100%",
                                    padding: "10px 12px",
                                    textAlign: "left",
                                    border: "none",
                                    background: "transparent",
                                    color: "inherit",
                                    cursor: "pointer",
                                  }}
                                >
                                  <strong>{skill.name}</strong>
                                  <span
                                    style={{ marginLeft: "8px", opacity: 0.65 }}
                                  >
                                    {skill.category}
                                  </span>
                                </button>
                              ))
                            ) : (
                              <div style={{ padding: "12px" }}>
                                No matching skills found.
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    </div>
                    {/* [END] SKILL-025 */}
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
                        max="60"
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
                      max="60"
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
