import React, { useState } from "react";
import { FilterSelect } from "./components";
import { createLooseProject, createProject } from "./api";
import { translateApiError } from "./i18n";

// Choosing the project for an upload or a hand entry. Reports only pair within
// a project, so every upload needs one; "Zonder project" (no project) is
// offered for users who do not work with projects, and gives the upload a
// project of its own (marked loose) when it is submitted.

export const LOOSE_PROJECT = "__loose__";
const CREATE_OPTION = "__create_project__";

// Loose projects belong to one upload each and are not offered again.
export function selectableProjects(projects) {
  return (projects || []).filter((project) => !project.is_loose);
}

// The project to send: the chosen one ({id, name}), or a new loose one.
export async function resolveProject(value, projects) {
  if (value === LOOSE_PROJECT) {
    return createLooseProject();
  }
  return (projects || []).find((project) => project.id === value) || { id: value, name: "" };
}

export function ProjectPicker({
  projects,
  value,
  onChange,
  onProjectCreated,
  disabled = false,
  language,
  t,
  className = "prepare-filter-select",
}) {
  const [isCreatorOpen, setIsCreatorOpen] = useState(false);
  const [newName, setNewName] = useState("");
  const [isCreating, setIsCreating] = useState(false);
  const [error, setError] = useState("");

  const options = [
    { value: LOOSE_PROJECT, label: t("project.loose") },
    ...selectableProjects(projects).map((project) => ({ value: project.id, label: project.name })),
    {
      value: CREATE_OPTION,
      label: t("analysis.newProject"),
      className: "filter-select-create-option",
      onSelect: () => setIsCreatorOpen(true),
    },
  ];

  async function create(event) {
    event.preventDefault();
    const name = newName.trim();
    if (!name || isCreating) return;
    setError("");
    setIsCreating(true);
    try {
      const project = await createProject({ name });
      onProjectCreated(project);
      onChange(project.id);
      setNewName("");
      setIsCreatorOpen(false);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setIsCreating(false);
    }
  }

  return (
    <div className="project-picker">
      <FilterSelect
        className={className}
        label={t("analysis.project")}
        value={value}
        onChange={(next) => {
          onChange(next);
          setIsCreatorOpen(false);
        }}
        options={options}
        disabled={disabled}
      />
      {isCreatorOpen && (
        <div className="project-create-popover">
          <input
            autoFocus
            value={newName}
            onChange={(event) => setNewName(event.target.value)}
            onKeyDown={(event) => {
              // Enter would otherwise submit the surrounding form.
              if (event.key === "Enter") create(event);
            }}
            placeholder={t("analysis.newProjectPlaceholder")}
            disabled={isCreating || disabled}
          />
          <div className="project-create-popover-actions">
            <button className="secondary-action inline" type="button" onClick={() => setIsCreatorOpen(false)}>
              {t("common.close")}
            </button>
            <button
              className="primary-action inline"
              type="button"
              onClick={create}
              disabled={!newName.trim() || isCreating || disabled}
            >
              {isCreating ? t("admin.saving") : t("analysis.createProject")}
            </button>
          </div>
          {error && <p className="error-text">{error}</p>}
        </div>
      )}
    </div>
  );
}
