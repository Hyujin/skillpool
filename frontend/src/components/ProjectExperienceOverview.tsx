import { Link } from "react-router-dom";
import { terms } from "../api/assignmentLifecycleApi";
/**
 * Module: ProjectExperienceOverview.tsx
 * Project: SkillPool
 * Description: Display authenticated employee project experience.
 * Revision History:
 *   2026-11-11 | Initial creation | Connect project experience to FastAPI
 */

import { useEffect, useState, type FormEvent } from "react";
import { authFetch } from "../api/authFetch";

// [START] PROJUI-001: Define project experience response
interface ProjectExperience {
  id: number;
  project_id: number;
  name: string;
  client_name: string | null;
  description: string | null;
  source: "employee" | "manager";
  created_by: number;
  start_date: string;
  end_date: string | null;
  created_at: string;
  role: string;
  responsibilities: string | null;
  assigned_at: string;
  assignment_id: number;
  assignment_start_date?: string | null;
  assignment_end_date?: string | null;
  assignment_status?: string;
  allocation_percent?: number | null;
  completed_at?: string | null;
  cancelled_at?: string | null;
  effective_end_date?: string | null;
  cancellation_reason?: string | null;
  pending_change_id?: number | null;
  proposed_start_date?: string | null;
  proposed_end_date?: string | null;
  proposed_allocation?: number | null;
}
// [END] PROJUI-001

function ProjectExperienceOverview({ assignmentRevision = 0 }: { assignmentRevision?: number }) {
  // [START] PROJUI-002: Manage project experience state
  const [projects, setProjects] = useState<ProjectExperience[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  // [END] PROJUI-002

  // [START] PROJUI-005: Manage Add Project form
  const [isAddOpen, setIsAddOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState<string | null>(null);

  const [name, setName] = useState("");
  const [clientName, setClientName] = useState("");
  const [description, setDescription] = useState("");
  const [startDate, setStartDate] = useState("");
  const [endDate, setEndDate] = useState("");
  const [role, setRole] = useState("");
  const [responsibilities, setResponsibilities] = useState("");

  // [START] PROJUI-012: Manage Delete Project confirmation
  const [deletingProject, setDeletingProject] =
    useState<ProjectExperience | null>(null);

  const [isDeleting, setIsDeleting] = useState(false);
  // [END] PROJUI-012

  {
    /* [START] PROJUI-009: Project pagination state */
  }
  const PROJECTS_BATCH_SIZE = 2;
  const [visibleCount, setVisibleCount] = useState(PROJECTS_BATCH_SIZE);

  const visibleProjects = projects.slice(0, visibleCount);
  const hasMoreProjects = visibleCount < projects.length;
  {
    /* [END] PROJUI-009 */
  }

  function resetForm() {
    setName("");
    setClientName("");
    setDescription("");
    setStartDate("");
    setEndDate("");
    setRole("");
    setResponsibilities("");
  }

  function closeAddModal() {
    if (saving) return;

    setIsAddOpen(false);
    setEditingProject(null);
    setError(null);
  }

  // [END] PROJUI-005

  // [START] PROJUI-010: Manage Edit Project state
  const [editingProject, setEditingProject] =
    useState<ProjectExperience | null>(null);

  function openEditProject(project: ProjectExperience) {
    if (project.source !== "employee") return;

    setError(null);
    setMessage(null);

    setName(project.name);
    setClientName(project.client_name ?? "");
    setDescription(project.description ?? "");
    setStartDate(project.start_date);
    setEndDate(project.end_date ?? "");
    setRole(project.role);
    setResponsibilities(project.responsibilities ?? "");

    setEditingProject(project);
    setIsAddOpen(true);
  }
  // [END] PROJUI-010

  // [START] PROJUI-003: Retrieve employee project experience
  useEffect(() => {
    const controller = new AbortController();

    async function loadProjects() {
      try {
        const response = await authFetch("/projects/me", {
          signal: controller.signal,
        });

        if (!response.ok) {
          if (response.status === 401) {
            throw new Error("Your session has expired. Please log in again.");
          }

          throw new Error(
            `Unable to load project experience (HTTP ${response.status}).`,
          );
        }

        const data: ProjectExperience[] = await response.json();

        if (!controller.signal.aborted) {
          setProjects(data);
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

    loadProjects();

    return () => controller.abort();
  }, [assignmentRevision]);
  // [END] PROJUI-003

  // [START] PROJUI-006: Create employee project experience

  async function handleAddProject(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    if (saving) return;

    setError(null);
    setMessage(null);

    if (!name.trim() || !role.trim() || !startDate) {
      setError("Please complete all required fields.");
      return;
    }

    if (endDate && endDate < startDate) {
      setError("End date cannot be earlier than start date.");
      return;
    }

    const isEditing = editingProject !== null;

    setSaving(true);

    try {
      const response = await authFetch(
        isEditing
          ? `/projects/me/${editingProject.project_id}`
          : "/projects/me",
        {
          method: isEditing ? "PATCH" : "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            name: name.trim(),
            client_name: clientName.trim() || null,
            description: description.trim() || null,
            start_date: startDate,
            end_date: endDate || null,
            role: role.trim(),
            responsibilities: responsibilities.trim() || null,
          }),
        },
      );

      if (!response.ok) {
        if (response.status === 401) {
          throw new Error("Your session has expired. Please log in again.");
        }

        if (response.status === 404) {
          throw new Error("Project not found or cannot be edited.");
        }

        if (response.status === 422) {
          throw new Error(
            "Invalid project details. Please check your entries.",
          );
        }

        throw new Error(
          `Unable to ${isEditing ? "update" : "add"} project (HTTP ${response.status}).`,
        );
      }

      // Reload complete project and assignment information.
      const refreshResponse = await authFetch("/projects/me");

      if (!refreshResponse.ok) {
        throw new Error(
          "Project saved, but the list could not be refreshed. Reload the page.",
        );
      }

      const updatedProjects: ProjectExperience[] = await refreshResponse.json();

      setProjects(updatedProjects);

      setMessage(
        `${name.trim()} ${isEditing ? "updated" : "added"} successfully.`,
      );

      resetForm();
      setEditingProject(null);
      setIsAddOpen(false);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "An unexpected error occurred.",
      );
    } finally {
      setSaving(false);
    }
  }

  // [END] PROJUI-006

  // [START] PROJUI-013: Delete employee-created project
  async function handleDeleteProject() {
    if (!deletingProject || isDeleting || saving) return;

    const projectToDelete = deletingProject;

    // Manager-assigned projects cannot be deleted by employees.
    if (projectToDelete.source !== "employee") {
      setError("Manager-assigned projects cannot be deleted.");
      setDeletingProject(null);
      return;
    }

    setIsDeleting(true);
    setError(null);
    setMessage(null);

    try {
      const response = await authFetch(
        `/projects/me/${projectToDelete.project_id}`,
        {
          method: "DELETE",
        },
      );

      if (!response.ok) {
        if (response.status === 401) {
          throw new Error("Your session has expired. Please log in again.");
        }

        if (response.status === 404) {
          throw new Error(
            "Project not found or you do not have permission to delete it.",
          );
        }

        throw new Error(`Unable to delete project (HTTP ${response.status}).`);
      }

      // Remove the deleted project from the dashboard.
      setProjects((previous) =>
        previous.filter(
          (project) => project.project_id !== projectToDelete.project_id,
        ),
      );

      setMessage(`${projectToDelete.name} deleted successfully.`);

      setDeletingProject(null);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "An unexpected error occurred.",
      );
    } finally {
      setIsDeleting(false);
    }
  }
  // [END] PROJUI-013

  // [START] PROJUI-004: Render project experience panel
  return (
    <article className="dashboard-panel">
      {/* [START] PROJUI-007: Add Project button */}
      <div className="skills-panel-header">
        <h3>Project Experience</h3>

        <button
          type="button"
          className="skills-add-button"
          disabled={loading || saving}
          onClick={() => {
            setEditingProject(null);
            resetForm();
            setError(null);
            setMessage(null);
            setIsAddOpen(true);
          }}
        >
          + Add Project
        </button>
      </div>

      {/* [START] PROJUI-009: Display project success message */}
      {message && (
        <p role="status" className="skills-message skills-message-success">
          {message}
        </p>
      )}
      {/* [END] PROJUI-009 */}

      {/* [START] PROJUI-008: Add Project modal */}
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
            aria-labelledby="add-project-title"
            style={{ maxHeight: "90vh", overflowY: "auto" }}
          >
            <div className="skills-modal-header">
              <h3 id="add-project-title">
                {editingProject
                  ? "Edit Project Experience"
                  : "Add Project Experience"}
              </h3>

              <button
                type="button"
                className="skills-modal-close"
                aria-label="Close Add Project"
                disabled={saving}
                onClick={closeAddModal}
              >
                ×
              </button>
            </div>

            <p className="skills-description">
              Add a project you've worked on and describe your contributions.
            </p>

            {error && (
              <p role="alert" className="skills-message skills-message-error">
                {error}
              </p>
            )}

            <form className="skills-form" onSubmit={handleAddProject}>
              <div className="skills-field">
                <label htmlFor="project-name">Project Name *</label>
                <input
                  id="project-name"
                  type="text"
                  maxLength={200}
                  value={name}
                  onChange={(event) => setName(event.target.value)}
                  required
                />
              </div>

              <div className="skills-field">
                <label htmlFor="project-client">Client Name</label>
                <input
                  id="project-client"
                  type="text"
                  maxLength={150}
                  value={clientName}
                  onChange={(event) => setClientName(event.target.value)}
                />
              </div>

              <div className="skills-field">
                <label htmlFor="project-description">Description</label>
                <textarea
                  id="project-description"
                  maxLength={2000}
                  rows={3}
                  value={description}
                  onChange={(event) => setDescription(event.target.value)}
                />
              </div>

              <div className="skills-field-row">
                <div className="skills-field">
                  <label htmlFor="project-start">Start Date *</label>
                  <input
                    id="project-start"
                    type="date"
                    value={startDate}
                    onChange={(event) => setStartDate(event.target.value)}
                    required
                  />
                </div>

                <div className="skills-field">
                  <label htmlFor="project-end">End Date</label>
                  <input
                    id="project-end"
                    type="date"
                    min={startDate || undefined}
                    value={endDate}
                    onChange={(event) => setEndDate(event.target.value)}
                  />
                </div>
              </div>

              <div className="skills-field">
                <label htmlFor="project-role">Your Role *</label>
                <input
                  id="project-role"
                  type="text"
                  maxLength={150}
                  value={role}
                  onChange={(event) => setRole(event.target.value)}
                  required
                />
              </div>

              <div className="skills-field">
                <label htmlFor="project-responsibilities">
                  Responsibilities
                </label>
                <textarea
                  id="project-responsibilities"
                  maxLength={2000}
                  rows={3}
                  value={responsibilities}
                  onChange={(event) => setResponsibilities(event.target.value)}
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
                  {saving ? "Saving..." : "Save Project"}
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
      {/* [END] PROJUI-008 */}

      {/* [END] PROJUI-007 */}

      {loading ? (
        <p>Loading project experience...</p>
      ) : error ? (
        <p role="alert" className="skills-message skills-message-error">
          {error}
        </p>
      ) : projects.length === 0 ? (
        <div className="dashboard-empty-state">
          <div className="dashboard-empty-icon" aria-hidden="true">
            ▤
          </div>
          <h4>No projects yet</h4>
          <p>
            Projects you've worked on and your contributions will appear here.
          </p>
        </div>
      ) : (
        <ul className="skills-list">
          {visibleProjects.map((project) => (
            <li key={project.assignment_id}>
              {/* [START] PROJUI-011: Edit employee-created project */}
              <div className="skills-item-header">
                <strong>{project.name}</strong>

                {project.source === "employee" && (
                  <div className="skills-item-actions">
                    <button
                      type="button"
                      className="skills-edit-button"
                      disabled={saving || isDeleting}
                      onClick={() => openEditProject(project)}
                    >
                      Edit
                    </button>

                    {/* [START] PROJUI-014: Open Delete Project confirmation */}
                    <button
                      type="button"
                      className="skills-delete-button"
                      disabled={saving || isDeleting}
                      onClick={() => {
                        setError(null);
                        setMessage(null);
                        setDeletingProject(project);
                      }}
                    >
                      Delete
                    </button>
                    {/* [END] PROJUI-014 */}
                  </div>
                )}
              </div>
              {/* [END] PROJUI-011 */}

              <p>{project.role}</p>

              {project.client_name && <p>Client: {project.client_name}</p>}

              <p>
                {(project.source === "manager" && project.assignment_start_date) || project.start_date}
                {" — "}
                {(project.source === "manager" && project.assignment_end_date) || project.end_date || "Present"}
                {project.source === "manager" && project.assignment_status && project.assignment_status !== "UNKNOWN" &&
                  <> · {project.assignment_status.toLowerCase()}{project.allocation_percent != null && ` · ${project.allocation_percent}% allocation`}</>}
              </p>
              {project.source === "manager" && project.pending_change_id && <p>
                Pending assignment changes: {terms(project.proposed_start_date ?? null, project.proposed_end_date ?? null,
                  project.proposed_allocation ?? null)}. <Link to="/dashboard?section=inbox">Review in Inbox</Link>
              </p>}
              {project.source === "manager" && (project.completed_at || project.cancelled_at) && <p>
                {project.completed_at ? "Completed" : "Cancelled"} on {new Date(project.completed_at ?? project.cancelled_at!).toLocaleDateString()}
                {project.effective_end_date ? ` · Last effective day: ${project.effective_end_date}` : " · Ended before work started"}
                {project.cancellation_reason && ` · ${project.cancellation_reason}`}
              </p>}

              {project.description && <p>{project.description}</p>}

              {project.responsibilities && (
                <p>Responsibilities: {project.responsibilities}</p>
              )}

              <p>
                {project.source === "manager"
                  ? "Manager-assigned project"
                  : "Self-reported project"}
              </p>
            </li>
          ))}
        </ul>
      )}

      {/* [START] PROJUI-010: Project pagination controls */}
      <div className="skills-bottom-actions">
        <div className="skills-pagination-actions">
          {hasMoreProjects && (
            <button
              type="button"
              onClick={() =>
                setVisibleCount((count) =>
                  Math.min(count + PROJECTS_BATCH_SIZE, projects.length),
                )
              }
            >
              Load More
            </button>
          )}

          {visibleCount > PROJECTS_BATCH_SIZE && !hasMoreProjects && (
            <button
              type="button"
              onClick={() => setVisibleCount(PROJECTS_BATCH_SIZE)}
            >
              Show Less
            </button>
          )}
        </div>

        {visibleCount > PROJECTS_BATCH_SIZE && (
          <button
            type="button"
            className="skills-expand-button"
            onClick={() => setVisibleCount(PROJECTS_BATCH_SIZE)}
          >
            Collapse
          </button>
        )}
      </div>
      {/* [END] PROJUI-010 */}

      {/* [START] PROJUI-015: Delete Project confirmation modal */}
      {deletingProject && (
        <div
          className="skills-modal-overlay"
          onMouseDown={(event) => {
            if (event.target === event.currentTarget && !isDeleting) {
              setDeletingProject(null);
            }
          }}
        >
          <div
            className="skills-modal"
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="delete-project-title"
            aria-describedby="delete-project-description"
          >
            <div className="skills-modal-header">
              <h3 id="delete-project-title">Delete Project</h3>

              <button
                type="button"
                className="skills-modal-close"
                aria-label="Close Delete Project"
                disabled={isDeleting}
                onClick={() => setDeletingProject(null)}
              >
                ×
              </button>
            </div>

            <p id="delete-project-description">
              Are you sure you want to delete{" "}
              <strong>{deletingProject.name}</strong>?
            </p>

            <p className="skills-description">This action cannot be undone.</p>

            {error && (
              <p role="alert" className="skills-message skills-message-error">
                {error}
              </p>
            )}

            <div className="skills-form-actions">
              <button
                type="button"
                className="skills-cancel-button"
                disabled={isDeleting}
                onClick={() => setDeletingProject(null)}
              >
                Cancel
              </button>

              <button
                type="button"
                className="skills-delete-button"
                disabled={isDeleting || saving}
                onClick={handleDeleteProject}
              >
                {isDeleting ? "Deleting..." : "Confirm Delete"}
              </button>
            </div>
          </div>
        </div>
      )}
      {/* [END] PROJUI-015 */}
    </article>
  );
  // [END] PROJUI-004
}

export default ProjectExperienceOverview;
