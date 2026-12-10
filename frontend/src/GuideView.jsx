import React from "react";
import { GUIDE_META, STEPS } from "./guideContent";
import { assetUrl } from "./utils";

function GuidePage({ language, t }) {
  return (
    <div className="guide-page">
      <nav className="guide-toc" aria-label={t("guide.contents")}>
        <div className="guide-toc-brand">
          <span className="guide-logo-mark" aria-hidden="true" />
          <span className="guide-toc-title">{GUIDE_META.title[language]}</span>
        </div>

        <p className="guide-toc-label">{t("guide.contents")}</p>

        <div className="guide-toc-list">
          {STEPS.map((step) => (
            <a key={step.id} href={`#${step.id}`} className="guide-toc-item">
              <span className="guide-toc-badge">{step.number}</span>
              {step.title[language]}
            </a>
          ))}
        </div>

        <p className="guide-toc-footnote">{t("guide.growNote")}</p>
      </nav>

      <div className="guide-content">
        <header className="guide-header">
          <h1>{GUIDE_META.title[language]}</h1>
          <p className="guide-subtitle">{GUIDE_META.subtitle[language]}</p>
          <p className="guide-intro">{GUIDE_META.intro[language]}</p>
        </header>

        {STEPS.map((step) => (
          <section key={step.id} id={step.id} className="guide-step">
            <div className="guide-step-heading">
              <span className="guide-step-badge">{step.number}</span>
              <h2>{step.title[language]}</h2>
            </div>

            {step.body[language].map((line, index) => (
              <p key={index} className="guide-step-body">
                {line}
              </p>
            ))}

            <div className="guide-shots">
              {step.shots.map((shot) => (
                <figure key={shot.image} className="guide-shot">
                  <img src={assetUrl(shot.image)} alt={shot.alt[language]} loading="lazy" onError={(e) => { e.currentTarget.closest("figure").style.display = "none"; }} />
                  {shot.caption && <figcaption>{shot.caption[language]}</figcaption>}
                </figure>
              ))}
            </div>
          </section>
        ))}
      </div>
    </div>
  );
}

export default GuidePage;
