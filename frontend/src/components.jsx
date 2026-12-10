import React, { useEffect, useRef, useState } from "react";
import { ISO_LANGUAGES } from "./i18n";
import { describeIncomplete } from "./transparency";

export function LanguageSwitcher({ language, onLanguageChange, compact = false, t }) {
  return (
    <div className={compact ? "language-switch compact" : "language-switch"}>
      {!compact && (
        <div>
          <span>{t("language.label")}</span>
          <small>{t("language.iso")}</small>
        </div>
      )}
      <div className="language-options" role="group" aria-label={t("language.label")}>
        {ISO_LANGUAGES.map((option) => (
          <button
            className={option.code === language ? "active" : ""}
            key={option.code}
            type="button"
            onClick={() => onLanguageChange(option.code)}
            title={option.name}
          >
            {option.code}
          </button>
        ))}
      </div>
    </div>
  );
}

export function Icon({ name }) {
  const icons = {
    upload: (
      <>
        <path d="M12 16V4" />
        <path d="M7 9l5-5 5 5" />
        <path d="M5 15v3.5A1.5 1.5 0 0 0 6.5 20h11a1.5 1.5 0 0 0 1.5-1.5V15" />
      </>
    ),
    analyse: (
      <>
        <path d="M4 19V5" />
        <path d="M4 19h16" />
        <path d="M8 16v-5" />
        <path d="M12 16V8" />
        <path d="M16 16v-9" />
      </>
    ),
    files: (
      <>
        <path d="M4 7.5A1.5 1.5 0 0 1 5.5 6H10l2 2h6.5A1.5 1.5 0 0 1 20 9.5v7A1.5 1.5 0 0 1 18.5 18h-13A1.5 1.5 0 0 1 4 16.5z" />
        <path d="M4 10h16" />
      </>
    ),
    flask: (
      <>
        <path d="M9 3.5h6" />
        <path d="M10 3.5v5.2l-4.8 8.4A2.2 2.2 0 0 0 7.1 20.5h9.8a2.2 2.2 0 0 0 1.9-3.4L14 8.7V3.5" />
        <path d="M7.6 15.5h8.8" />
        <path d="M10 11.5h4" />
      </>
    ),
    pdf: (
      <>
        <path d="M7 3.5h7l3 3V20H7z" />
        <path d="M14 3.5V7h3" />
        <path d="M9 15h1.2a1.2 1.2 0 0 0 0-2.4H9V17" />
        <path d="M13 17v-4.4h1.1a2.2 2.2 0 0 1 0 4.4z" />
        <path d="M17 17v-4.4h2" />
        <path d="M17 14.8h1.5" />
      </>
    ),
    eye: (
      <>
        <path d="M3.5 12s3-5.5 8.5-5.5S20.5 12 20.5 12s-3 5.5-8.5 5.5S3.5 12 3.5 12z" />
        <path d="M12 14.5a2.5 2.5 0 1 0 0-5 2.5 2.5 0 0 0 0 5z" />
      </>
    ),
    external: (
      <>
        <path d="M14 5h5v5" />
        <path d="M10 14 19 5" />
        <path d="M19 14v4.5A1.5 1.5 0 0 1 17.5 20h-12A1.5 1.5 0 0 1 4 18.5v-12A1.5 1.5 0 0 1 5.5 5H10" />
      </>
    ),
    trash: (
      <>
        <path d="M5 7h14" />
        <path d="M10 11v6" />
        <path d="M14 11v6" />
        <path d="M8 7l.6-2h6.8L16 7" />
        <path d="M7 7l.8 13h8.4L17 7" />
      </>
    ),
    search: (
      <>
        <path d="M10.5 17a6.5 6.5 0 1 0 0-13 6.5 6.5 0 0 0 0 13z" />
        <path d="m15.5 15.5 4 4" />
      </>
    ),
    refresh: (
      <>
        <path d="M20 6v5h-5" />
        <path d="M4 18v-5h5" />
        <path d="M18.4 9A7 7 0 0 0 6.1 6.7L4 9" />
        <path d="M5.6 15a7 7 0 0 0 12.3 2.3L20 15" />
      </>
    ),
    shield: (
      <>
        <path d="M12 3.5 19 6v5.5c0 4.2-2.7 7.2-7 9-4.3-1.8-7-4.8-7-9V6z" />
        <path d="M9.5 12.2 11.2 14l3.5-4" />
      </>
    ),
    monitor: (
      <>
        <path d="M4 18.5h16" />
        <path d="M5.5 17V6.5A1.5 1.5 0 0 1 7 5h10a1.5 1.5 0 0 1 1.5 1.5V17" />
        <path d="M8 13l2.2-2.4 2 1.8L16 8" />
        <path d="M8 8h1" />
      </>
    ),
    collapse: (
      <>
        <path d="M5 5v14" />
        <path d="M19 12H9" />
        <path d="M13 8l-4 4 4 4" />
      </>
    ),
    expand: (
      <>
        <path d="M19 5v14" />
        <path d="M5 12h10" />
        <path d="M11 8l4 4-4 4" />
      </>
    ),
    chevron: (
      <>
        <path d="m6 9 6 6 6-6" />
      </>
    ),
    edit: (
      <>
        <path d="M4 20h4.5L19 9.5a2.1 2.1 0 0 0-3-3L5.5 17z" />
        <path d="m14.5 8.5 3 3" />
      </>
    ),
    grid: (
      <>
        <path d="M4 4h6v6H4z" />
        <path d="M14 4h6v6h-6z" />
        <path d="M4 14h6v6H4z" />
        <path d="M14 14h6v6h-6z" />
      </>
    ),
    rows: (
      <>
        <path d="M5 7h14" />
        <path d="M5 12h14" />
        <path d="M5 17h14" />
      </>
    ),
    menu: (
      <>
        <path d="M4 7h16" />
        <path d="M4 12h16" />
        <path d="M4 17h16" />
      </>
    ),
    guide: (
      <>
        <path d="M4 5.5c2-1 5-1 7 .5v13c-2-1.5-5-1.5-7-.5z" />
        <path d="M20 5.5c-2-1-5-1-7 .5v13c2-1.5 5-1.5 7-.5z" />
      </>
    ),
    info: (
      <>
        <path d="M12 20.5a8.5 8.5 0 1 0 0-17 8.5 8.5 0 0 0 0 17z" />
        <path d="M12 11v5.5" />
        <path d="M12 7.8v.1" />
      </>
    ),
    warning: (
      <>
        <path d="M10.4 4.6 3.3 17.3A1.8 1.8 0 0 0 4.9 20h14.2a1.8 1.8 0 0 0 1.6-2.7L13.6 4.6a1.8 1.8 0 0 0-3.2 0z" />
        <path d="M12 9.5v4.5" />
        <path d="M12 16.9v.1" />
      </>
    ),
    link: (
      <>
        <path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1.2 1.2" />
        <path d="M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1.2-1.2" />
      </>
    ),
    check: <path d="m5 12.5 4.5 4.5L19 7.5" />,
  };

  return (
    <svg aria-hidden="true" className="app-icon" fill="none" viewBox="0 0 24 24">
      {icons[name]}
    </svg>
  );
}

export function FilterSelect({ label, value, onChange, options, disabled = false, className = "" }) {
  const [isOpen, setIsOpen] = useState(false);
  const menuRef = useRef(null);
  const selectedOption = options.find((option) => option.value === value) || options[0];
  const pinnedOptions = options.filter((option) => option.className?.includes("filter-select-create-option"));
  const menuOptions = options.filter((option) => !option.className?.includes("filter-select-create-option"));

  function handleOptionSelect(option) {
    if (option.onSelect) {
      option.onSelect();
    } else {
      onChange(option.value);
    }
    setIsOpen(false);
  }

  useEffect(() => {
    if (!isOpen) {
      return undefined;
    }
    function handlePointerDown(event) {
      if (menuRef.current && !menuRef.current.contains(event.target)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("pointerdown", handlePointerDown);
    return () => document.removeEventListener("pointerdown", handlePointerDown);
  }, [isOpen]);

  return (
    <div className={`filter-select-field ${className}`} ref={menuRef}>
      <span>{label}</span>
      <button
        className="filter-select-button"
        type="button"
        aria-haspopup="listbox"
        aria-expanded={isOpen}
        disabled={disabled}
        onClick={() => {
          if (!disabled) {
            setIsOpen((current) => !current);
          }
        }}
      >
        <strong>{selectedOption?.label}</strong>
        <Icon name="chevron" />
      </button>
      {isOpen && !disabled && (
        <div className={`filter-select-menu ${pinnedOptions.length ? "has-pinned-option" : ""}`} role="listbox">
          <div className="filter-select-options-scroll">
            {menuOptions.map((option) => (
              <button
                className={[
                  option.value === value ? "active" : "",
                  option.className || "",
                ]
                  .filter(Boolean)
                  .join(" ")}
                key={option.value}
                type="button"
                role="option"
                aria-selected={option.value === value}
                onClick={() => handleOptionSelect(option)}
              >
                {option.label}
              </button>
            ))}
          </div>
          {pinnedOptions.length > 0 && (
            <div className="filter-select-pinned-options">
              {pinnedOptions.map((option) => (
                <button
                  className={[
                    option.value === value ? "active" : "",
                    option.className || "",
                  ]
                    .filter(Boolean)
                    .join(" ")}
                  key={option.value}
                  type="button"
                  role="option"
                  aria-selected={option.value === value}
                  onClick={() => handleOptionSelect(option)}
                >
                  {option.label}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// The ranking's tag for a score resting on less than half its criteria'
// weight; the tooltip gives the count and the weight share.
export function IncompleteTag({ coverage, t }) {
  return (
    <span className="incomplete-tag" title={describeIncomplete(coverage, t)}>
      <Icon name="warning" />
      {t("transparency.incomplete")}
    </span>
  );
}

export function PageHelp({ steps, language, t }) {
  const [isHoverOpen, setIsHoverOpen] = useState(false);
  const [isClickOpen, setIsClickOpen] = useState(false);
  const wrapperRef = useRef(null);
  const isOpen = isHoverOpen || isClickOpen;

  function closeAll() {
    setIsHoverOpen(false);
    setIsClickOpen(false);
  }

  useEffect(() => {
    if (!isOpen) {
      return undefined;
    }
    function handlePointerDown(event) {
      if (wrapperRef.current && !wrapperRef.current.contains(event.target)) {
        closeAll();
      }
    }
    function handleKeyDown(event) {
      if (event.key === "Escape") {
        closeAll();
      }
    }
    document.addEventListener("pointerdown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [isOpen]);

  if (!steps || steps.length === 0) {
    return null;
  }

  return (
    <div
      className="page-help"
      ref={wrapperRef}
      onMouseEnter={() => setIsHoverOpen(true)}
      onMouseLeave={() => setIsHoverOpen(false)}
    >
      <button
        aria-expanded={isOpen}
        aria-haspopup="dialog"
        aria-label={t("guide.pageHelpLabel")}
        className="page-help-trigger"
        type="button"
        onClick={() => setIsClickOpen((value) => !value)}
      >
        <Icon name="info" />
      </button>
      {isOpen && (
        <div aria-label={t("guide.pageHelpLabel")} className="page-help-panel" role="dialog">
          {steps.map((step) => (
            <div className="page-help-step" key={step.id}>
              <div aria-level="3" className="page-help-step-title" role="heading">
                {step.title[language]}
              </div>
              {(step.help ?? step.body)[language].map((line, index) => (
                <div className="page-help-step-body" key={index}>
                  {line}
                </div>
              ))}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
