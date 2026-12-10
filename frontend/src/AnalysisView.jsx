import React, { useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Icon, FilterSelect, IncompleteTag, PageHelp } from "./components";
import { getStepsForPage } from "./guideContent";
import ScoreDetailPanel from "./ScoreDetailPanel";
import NormEditor, { describeOverride, fromSavedNorms, overridesForApi } from "./NormEditor";
import { PairingPanel } from "./PairingPanel";
import {
  averageCoverage,
  describeGrainSize,
  formatCoverageCount,
  hasNoMeasuredCriteria,
  isLowCoverage,
  measuredScore,
  rankingGrainFilter,
} from "./transparency";
import { buildReport } from "./report/buildReport";
import { RADAR_APPLICATION_ZONES, RADAR_GRID_LEVELS } from "./radarZones";

import {
  Chart as ChartJS,  CategoryScale,
  Filler,
  LinearScale,
  BarElement,
  LineElement,
  PointElement,
  RadialLinearScale,
  Tooltip,
  Legend,
} from "chart.js";
import { Bar, Radar, getElementAtEvent } from "react-chartjs-2";
import {
  deleteSample,
  createProject,
  createProjectSampleGroup,
  deleteProject,
  deleteProjectSampleGroup,
  getAnalysisData,
  getDocumentFileBlob,
  getJob,
  getSamplesGrainSize,
  getSavedNorms,
  listDocumentPages,
  listDocumentSamples,
  listDocuments,
  listProjectSampleGroups,
  listProjects,
  listSamples,
  logClientActivity,
  processDocument,
  runAnalysis,
  runAnalysisDistance,
  saveNorms,
  uploadNormTemplate,
  updateDocument,
  updateSample,
  updateSamplesProject,
} from "./api";
import {
  DEFAULT_LANGUAGE,
  createTranslator,
  getLocale,
  translateApiError,
  translateJobMessage,
} from "./i18n";
import {
  formatDateTime,
  formatDurationMs,
  formatPageInput,
  formatParameterName,
  formatSampleCount,
  formatSourceReportCount,
  formatStatus,
  formatValue,
  getChartPalette,
  hexToRgbString,
  readRecentAnalyses,
  readThemeColor,
  parsePageInput,
  truncateEnd,
  truncateMiddle,
  UI_TEXT_LIMITS,
  writeRecentAnalyses,
} from "./utils";

ChartJS.register(
  CategoryScale,
  LinearScale,
  BarElement,
  PointElement,
  LineElement,
  RadialLinearScale,
  Tooltip,
  Legend,
  Filler,
);

const RAW_PARAMETER_DISPLAY_ORDER = [
  "Grenswaarden",
  "Zandgehalte (% ds)",
  "Siltgehalte (% ds)",
  "Lutumgehalte (% ds)",
  "Leemfractie lutum+silt (% ds)",
  "Fractie 63-250um (% ds)",
  "Fractie 250um-2mm (% ds)",
  "Organische stof + lutum (% ds)",
  "Minerale Delen < 2um",
  "Minerale Delen < 16um",
  "Minerale Delen < 63um",
  "Minerale Delen < 250um",
  "Zand (63um < fractie < 2mm)",
  "(250um < fractie < 2mm)",
  "(63um < fractie < 250um)",
  "Silt (2um < fractie < 63um)",
  "(20 < fractie < 63um)",
  "Leemfractie (fractie < 10um)",
  "Lutum (fractie < 2um)",
  "Leem (lutum+silt)",
  "Korrelverdeling (D60/D10)",
  "Korrelverdeling (M50)",
  "Gehalte organische koolstof (TOC)",
  "Gloeiverlies",
  "Gehalte organische stof",
  "Kalk (CaCO3)",
  "pH-waarde",
  "Grof materiaal > 2 mm",
  "Bodemvreemd",
  "Fosfor voorraad",
  "Fosfor totaal (destructie)",
  "Fosfor beschikbaar",
  "Stikstof totaal (N-Kjeldahl)",
  "Ammonium totaal",
  "Stikstof levering",
  "C/N verhouding",
  "Zware metalen",
  "Zware metalen beschikbaar",
  "Wateroplosbare Zouten (chloride)",
  "CEC",
  "CEC bezetting totaal",
  "CEC bezetting calcium",
  "CEC bezetting kalium",
  "CEC bezetting magnesium",
  "Kalium totaal",
  "Kalium totaal (destructie)",
  "Kalium beschikbaar",
  "Magnesium totaal",
  "Magnesium totaal (destructie)",
  "Magnesium beschikbaar",
  "Calcium totaal (in mmol Ca/L)",
  "Calcium totaal (destructie)",
  "Calcium beschikbaar",
  "Aluminium totaal",
  "Natrium totaal",
  "Natrium totaal (destructie)",
  "Natrium beschikbaar",
  "Zink totaal",
  "Zink beschikbaar",
  "Koper totaal",
  "Koper beschikbaar",
];


function withTimeout(promise, timeoutMs, message) {
  let timeoutId;
  const timeout = new Promise((_, reject) => {
    timeoutId = window.setTimeout(() => reject(new Error(message)), timeoutMs);
  });
  return Promise.race([promise, timeout]).finally(() => {
    window.clearTimeout(timeoutId);
  });
}

// null and undefined are "no value" and stay out of the mean (Number(null) is 0).
function averageNumbers(values) {
  const numericValues = values
    .filter((value) => value != null && value !== "")
    .map((value) => Number(value))
    .filter(Number.isFinite);
  if (!numericValues.length) {
    return null;
  }
  return numericValues.reduce((sum, value) => sum + value, 0) / numericValues.length;
}

// Individual mode has to keep each sample distinguishable, so the sample's own name
// wins. The group name is only a fallback for samples that have no name of their
// own; aggregate mode labels itself through getAggregateAnalysisLabel instead.
function getSampleLabelForMeta(sample) {
  return sample?.display_name || sample?.sample_group_name || sample?.id || "";
}

function getAggregateAnalysisLabel(sampleMeta, sampleIds, t) {
  const groupNames = Array.from(
    new Set(sampleMeta.map((sample) => sample?.sample_group_name).filter(Boolean)),
  );
  if (groupNames.length === 1) {
    return groupNames[0];
  }
  if (groupNames.length > 1) {
    const visibleNames = groupNames.slice(0, 2).join(", ");
    return groupNames.length > 2
      ? `${visibleNames} +${groupNames.length - 2}`
      : visibleNames;
  }
  return t("analysis.averageSampleLabel", { count: sampleIds.length });
}

function decorateAnalysisLabels(data, details, sampleMetaById) {
  const labelFor = (sampleId, fallback) => {
    const meta = sampleMetaById.get(sampleId);
    return getSampleLabelForMeta(meta) || fallback || sampleId;
  };
  const decoratedData = data
    ? {
        ...data,
        samples: (data.samples || []).map((sample) => ({
          ...sample,
          display_name: labelFor(sample.sample_id, sample.display_name),
        })),
      }
    : data;
  const decoratedDetails = details
    ? {
        ...details,
        samples: (details.samples || []).map((sample) => ({
          ...sample,
          display_name: labelFor(sample.sample_id, sample.display_name),
          scored_parameters: (sample.scored_parameters || []).map((row) => ({
            ...row,
            display_name: labelFor(row.sample_id, row.display_name),
          })),
          raw_parameters: (sample.raw_parameters || []).map((row) => ({
            ...row,
            display_name: labelFor(row.sample_id, row.display_name),
          })),
        })),
        scored_parameters: (details.scored_parameters || []).map((row) => ({
          ...row,
          display_name: labelFor(row.sample_id, row.display_name),
        })),
        raw_parameters: (details.raw_parameters || []).map((row) => ({
          ...row,
          display_name: labelFor(row.sample_id, row.display_name),
        })),
      }
    : details;
  return { data: decoratedData, details: decoratedDetails };
}

function buildAverageAnalysis(data, details, sampleIds, t, aggregateLabelOverride = "") {
  if (!data?.samples?.length) {
    return { data, details };
  }

  const aggregateId = `average:${sampleIds.slice().sort().join("|")}`;
  const aggregateLabel = aggregateLabelOverride || t("analysis.averageSampleLabel", { count: sampleIds.length });
  const targets =
    data.targets?.length
      ? data.targets
      : Array.from(new Set(data.samples.flatMap((sample) => Object.keys(sample.scores || {}))));
  const scores = {};
  const coverage = {};
  targets.forEach((target) => {
    // A member with no measured criterion for the target has no score, not 0.
    const average = averageNumbers(data.samples.map((sample) => measuredScore(sample, target)));
    if (average !== null) {
      scores[target] = average;
    }
    const averaged = averageCoverage(data.samples, target);
    if (averaged) {
      coverage[target] = averaged;
    }
  });
  // The samples behind the average, each with its own measured values, so the
  // score panel can show the spread and drill into one of them.
  const scoredBySample = new Map(
    (details?.samples || []).map((sample) => [sample.sample_id, sample.scored_parameters || []]),
  );
  const members = data.samples.map((sample) => ({
    ...sample,
    scored_parameters: scoredBySample.get(sample.sample_id) || [],
  }));

  const scoredGroups = new Map();
  (details?.samples || []).forEach((sample) => {
    (sample.scored_parameters || []).forEach((row) => {
      // The API sends a row with value null for every parameter a sample has
      // no value for; Number(null) is 0, so skip it before converting.
      if (row.value == null || row.value === "") {
        return;
      }
      const value = Number(row.value);
      if (!Number.isFinite(value)) {
        return;
      }
      const key = String(row.parameter || "");
      if (!key) {
        return;
      }
      const rows = scoredGroups.get(key) || [];
      rows.push({ row, value });
      scoredGroups.set(key, rows);
    });
  });

  const averagedScoredParameters = Array.from(scoredGroups.entries())
    .sort(([a], [b]) => a.localeCompare(b))
    .map(([parameter, rows]) => {
      const average = averageNumbers(rows.map((item) => item.value));
      const latest = rows
        .map((item) => item.row.updated_at)
        .filter(Boolean)
        .sort()
        .at(-1);
      return {
        ...rows[0].row,
        sample_id: aggregateId,
        display_name: aggregateLabel,
        document_id: "",
        document_title: aggregateLabel,
        parameter,
        value: average,
        updated_at: latest || rows[0].row.updated_at,
      };
    });

  const documentTitles = Array.from(
    new Set((details?.samples || []).flatMap((sample) => sample.document_titles || [])),
  ).filter(Boolean);

  return {
    data: {
      ...data,
      samples: [
        {
          sample_id: aggregateId,
          display_name: aggregateLabel,
          scores,
          coverage,
          members,
        },
      ],
      targets,
    },
    details: details
      ? {
          ...details,
          samples: [
            {
              sample_id: aggregateId,
              display_name: aggregateLabel,
              document_titles: documentTitles,
              scored_parameters: averagedScoredParameters,
              raw_parameters: [],
            },
          ],
          parameters: averagedScoredParameters.map((row) => row.parameter),
          scored_count: averagedScoredParameters.length,
        }
      : details,
  };
}

function AnalysePage({ initialDocumentId = "", language, refreshKey = 0, t }) {
  const [samples, setSamples] = useState([]);
  const [grainSizeBySample, setGrainSizeBySample] = useState({});
  const [documents, setDocuments] = useState([]);
  const [projects, setProjects] = useState([]);
  const [sampleGroups, setSampleGroups] = useState([]);
  const [selectedDocumentId, setSelectedDocumentId] = useState(initialDocumentId || "");
  const [documentPages, setDocumentPages] = useState([]);
  const [selectedPages, setSelectedPages] = useState([]);
  const [pageInput, setPageInput] = useState("");
  const [pageInputError, setPageInputError] = useState("");
  const [selectedProjectId, setSelectedProjectId] = useState("");
  const [newProjectName, setNewProjectName] = useState("");
  const [prepareJob, setPrepareJob] = useState(null);
  const [prepareStatus, setPrepareStatus] = useState("");
  const [prepareError, setPrepareError] = useState("");
  const [preparePdfUrl, setPreparePdfUrl] = useState("");
  const [preparePdfError, setPreparePdfError] = useState("");
  const [isPrepareModalOpen, setIsPrepareModalOpen] = useState(false);
  const [isPrepareLoading, setIsPrepareLoading] = useState(false);
  const [isCreatingProject, setIsCreatingProject] = useState(false);
  const autoOpenedDocumentKeyRef = useRef("");
  const [isOpeningDocumentAnalysis, setIsOpeningDocumentAnalysis] = useState(Boolean(initialDocumentId));
  const [selected, setSelected] = useState([]);
  const [analysis, setAnalysis] = useState(null);
  const [analysisSampleIds, setAnalysisSampleIds] = useState([]);
  // The account's saved norm changes; the backend applies them to every
  // analysis, the page shows them (banner, editor, report).
  const [normOverrides, setNormOverrides] = useState([]);
  const normOverridesKey = JSON.stringify(overridesForApi(normOverrides));
  const [analysisTargets, setAnalysisTargets] = useState([]);
  const [selectedTarget, setSelectedTarget] = useState("");
  const [distanceData, setDistanceData] = useState(null);
  const [distanceError, setDistanceError] = useState("");
  const [distanceLoading, setDistanceLoading] = useState(false);
  const [parameterData, setParameterData] = useState(null);
  const [selectedParameter, setSelectedParameter] = useState("");
  const [parameterQuery, setParameterQuery] = useState("");
  const [rawQuery, setRawQuery] = useState("");
  const [sampleSearch, setSampleSearch] = useState("");
  const [newSampleProjectName, setNewSampleProjectName] = useState("");
  const [newSampleGroupName, setNewSampleGroupName] = useState("");
  const [sampleGroupProjectId, setSampleGroupProjectId] = useState("");
  const [sampleProjectError, setSampleProjectError] = useState("");
  const [isCreatingSampleProject, setIsCreatingSampleProject] = useState(false);
  const [isCreatingSampleGroup, setIsCreatingSampleGroup] = useState(false);
  const [isMovingSamples, setIsMovingSamples] = useState(false);
  const [deletingSampleProjectId, setDeletingSampleProjectId] = useState("");
  const [deletingSampleGroupId, setDeletingSampleGroupId] = useState("");
  const [sampleProjectAction, setSampleProjectAction] = useState("");
  const [expandedSampleProjects, setExpandedSampleProjects] = useState({});
  const [editingSample, setEditingSample] = useState(null);
  const [sampleRenameDraft, setSampleRenameDraft] = useState("");
  const [sampleRenameError, setSampleRenameError] = useState("");
  const [isRenamingSample, setIsRenamingSample] = useState(false);
  const [deletingPickerSampleId, setDeletingPickerSampleId] = useState("");
  const [recentAnalyses, setRecentAnalyses] = useState(readRecentAnalyses);
  const [error, setError] = useState("");
  const [isLoading, setIsLoading] = useState(true);
  const [isAnalysing, setIsAnalysing] = useState(false);
  const [isPickerOpen, setIsPickerOpen] = useState(false);
  const [analysisViewMode, setAnalysisViewMode] = useState("individual");
  const [activeAnalysisMode, setActiveAnalysisMode] = useState("individual");

  const analysisSampleKey = useMemo(
    () => analysisSampleIds.slice().sort().join("|"),
    [analysisSampleIds],
  );

  const analysisColors = useMemo(() => {
    if (!analysis?.samples?.length) {
      return {};
    }
    const chartPalette = getChartPalette();
    const mapping = {};
    analysis.samples.forEach((sample, index) => {
      mapping[sample.sample_id] = chartPalette[index % chartPalette.length];
    });
    return mapping;
  }, [analysis]);

  const filteredSamples = useMemo(() => {
    const query = sampleSearch.trim().toLowerCase();
    if (!query) {
      return samples;
    }
    return samples.filter((sample) =>
      [
        sample.display_name,
        ...(sample.document_titles || []),
        sample.project_name,
        sample.sample_group_name,
        ...(sample.projects || []).map((project) => project?.name),
        sample.id,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase()
        .includes(query),
    );
  }, [sampleSearch, samples]);

  const selectedWithoutGrainSize = selected.filter((sampleId) =>
    describeGrainSize(grainSizeBySample[sampleId], t),
  ).length;

  const sampleProjectGroups = useMemo(() => {
    const query = sampleSearch.trim().toLowerCase();
    const groupsById = new Map();
    const noProjectId = "__no_project__";
    const noProjectGroup = {
      id: noProjectId,
      name: t("analysis.noProjectFolder"),
      samples: [],
      isFallback: true,
    };

    const groupsForProject = (projectId) => [
      {
        id: `${projectId}::__ungrouped__`,
        groupId: "",
        name: t("analysis.noSampleGroup"),
        samples: [],
        isFallback: true,
      },
      ...sampleGroups
        .filter((group) => group.project_id === projectId)
        .map((group) => ({
          id: group.id,
          groupId: group.id,
          name: group.name,
          samples: [],
          isFallback: false,
        })),
    ];

    // An upload done "without a project" has a project of its own (is_loose),
    // so its reports pair; on screen all of them form the one no-project folder.
    const looseProjectIds = new Set(projects.filter((project) => project.is_loose).map((project) => project.id));

    projects.forEach((project) => {
      if (looseProjectIds.has(project.id)) return;
      groupsById.set(project.id, {
        id: project.id,
        name: project.name,
        samples: [],
        sampleGroups: groupsForProject(project.id),
        isFallback: false,
        canDelete: Boolean(project.can_delete),
      });
    });

    filteredSamples.forEach((sample) => {
      const memberships = Array.isArray(sample.projects)
        ? sample.projects.filter((project) => project?.id && !looseProjectIds.has(project.id))
        : [];
      if (!memberships.length) {
        noProjectGroup.samples.push(sample);
        return;
      }
      memberships.forEach((project) => {
        if (!groupsById.has(project.id)) {
          groupsById.set(project.id, {
            id: project.id,
            name: project.name || t("analysis.untitledProjectFolder"),
            samples: [],
            sampleGroups: groupsForProject(project.id),
            isFallback: false,
          });
        }
        const projectGroup = groupsById.get(project.id);
        projectGroup.samples.push(sample);
        const matchingSampleGroup =
          project.id === sample.project_id && sample.sample_group_id
            ? projectGroup.sampleGroups.find((group) => group.groupId === sample.sample_group_id)
            : null;
        const sampleGroup = matchingSampleGroup || projectGroup.sampleGroups[0];
        sampleGroup.samples.push(sample);
      });
    });

    const groups = [...groupsById.values()]
      .filter((group) => !query || group.samples.length || group.name.toLowerCase().includes(query))
      .sort((a, b) => {
        if (b.samples.length !== a.samples.length) {
          return b.samples.length - a.samples.length;
        }
        return a.name.localeCompare(b.name);
      });

    if (noProjectGroup.samples.length) {
      groups.push(noProjectGroup);
    }

    return groups;
  }, [filteredSamples, projects, sampleGroups, sampleSearch, t]);

  const recentSamples = useMemo(
    () =>
      [...samples]
        .sort((a, b) => new Date(b.updated_at || b.created_at) - new Date(a.updated_at || a.created_at))
        .slice(0, 6),
    [samples],
  );
  const visibleRecentAnalyses = useMemo(() => {
    const availableSampleIds = new Set(samples.map((sample) => sample.id));

    return recentAnalyses.filter((item) => {
      const sampleIds = Array.isArray(item.sample_ids) ? item.sample_ids : [];
      return sampleIds.length > 0 && sampleIds.every((id) => availableSampleIds.has(id));
    });
  }, [recentAnalyses, samples]);

  const selectedDocument = useMemo(
    () => documents.find((document) => document.id === selectedDocumentId) || null,
    [documents, selectedDocumentId],
  );
  const selectedProjectName = useMemo(
    () =>
      projects.find((project) => project.id === selectedProjectId)?.name ||
      selectedDocument?.project_name ||
      "",
    [projects, selectedDocument?.project_name, selectedProjectId],
  );
  const dataPageNumbers = useMemo(
    () =>
      documentPages
        .filter((page) => page.classification === "data")
        .map((page) => Number(page.page_number)),
    [documentPages],
  );
  const canStartPreparedProcessing =
    selectedDocumentId &&
    selectedPages.length > 0 &&
    !pageInputError &&
    !isPrepareLoading &&
    !isAnalysing &&
    !["queued", "running"].includes(prepareJob?.status);

  function rememberRecentAnalysis(sampleIds, mode = "individual") {
    const sampleMeta = sampleIds
      .map((id) => samples.find((sample) => sample.id === id))
      .filter(Boolean);
    let label = sampleMeta.slice(0, 2).map(getSampleLabelForMeta).join(", ");
    if (sampleMeta.length === 1) {
      label = getSampleLabelForMeta(sampleMeta[0]);
    }
    if (mode === "average") {
      label = getAggregateAnalysisLabel(sampleMeta, sampleIds, t);
    }
    const nextItem = {
      id: `${mode}:${sampleIds.slice().sort().join("|")}::${Date.now()}`,
      sample_ids: sampleIds,
      analysis_mode: mode,
      label: label || t("analysis.recentUntitled"),
      sample_count: sampleIds.length,
      document_titles: Array.from(
        new Set(sampleMeta.flatMap((sample) => sample.document_titles || [])),
      ).slice(0, 3),
      updated_at: new Date().toISOString(),
    };
    setRecentAnalyses((current) => {
      const nextKey = `${mode}:${sampleIds.slice().sort().join("|")}`;
      const deduped = current.filter(
        (item) =>
          `${item.analysis_mode || "individual"}:${item.sample_ids?.slice().sort().join("|")}` !==
          nextKey,
      );
      const next = [nextItem, ...deduped].slice(0, 8);
      writeRecentAnalyses(next);
      return next;
    });
  }

  async function fetchSamples() {
    setError("");
    setIsLoading(true);
    try {
      const [data, groupData] = await Promise.all([listSamples(), listProjectSampleGroups()]);
      setSamples(data);
      setSampleGroups(groupData || []);
      // The grain-size warnings are a hint: fetched alongside, never blocking
      // the sample list or failing it.
      getSamplesGrainSize()
        .then((status) => setGrainSizeBySample(status || {}))
        .catch(() => setGrainSizeBySample({}));
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setIsLoading(false);
    }
  }

  async function fetchPreparationData() {
    setPrepareError("");
    setIsPrepareLoading(true);
    try {
      const [documentData, projectData, groupData] = await Promise.all([
        listDocuments(),
        listProjects(),
        listProjectSampleGroups(),
      ]);
      setDocuments(documentData || []);
      setProjects(projectData || []);
      setSampleGroups(groupData || []);
      const nextDocumentId = initialDocumentId || selectedDocumentId;
      const documentExists = (documentData || []).some((document) => document.id === nextDocumentId);
      if (
        (!nextDocumentId || !documentExists) &&
        (initialDocumentId || isPrepareModalOpen) &&
        documentData?.[0]?.id
      ) {
        setSelectedDocumentId(initialDocumentId || documentData[0].id);
      }
    } catch (err) {
      setPrepareError(translateApiError(err.message, language, t));
    } finally {
      setIsPrepareLoading(false);
    }
  }

  useEffect(() => {
    fetchSamples();
    fetchPreparationData();
  }, [refreshKey]);

  useEffect(() => {
    if (initialDocumentId) {
      setSelectedDocumentId(initialDocumentId);
    } else {
      setIsOpeningDocumentAnalysis(false);
    }
  }, [initialDocumentId]);

  useEffect(() => {
    const autoDocumentKey = initialDocumentId ? `${initialDocumentId}:${refreshKey}` : "";
    if (!autoDocumentKey || autoOpenedDocumentKeyRef.current === autoDocumentKey) {
      return undefined;
    }

    let cancelled = false;

    function wait(ms) {
      return new Promise((resolve) => {
        window.setTimeout(resolve, ms);
      });
    }

    async function openInitialDocumentAnalysis() {
      autoOpenedDocumentKeyRef.current = autoDocumentKey;
      setIsOpeningDocumentAnalysis(true);
      setError("");
      setAnalysis(null);
      try {
        let documentSamples = [];
        for (let attempt = 0; attempt < 10; attempt += 1) {
          documentSamples = await withTimeout(
            listDocumentSamples(initialDocumentId),
            7000,
            t("analysis.samplesTimedOut"),
          );
          if (cancelled || documentSamples.length) {
            break;
          }
          await wait(900);
        }
        if (cancelled) return;
        setSamples((current) => {
          const byId = new Map(current.map((sample) => [sample.id, sample]));
          (documentSamples || []).forEach((sample) => byId.set(sample.id, sample));
          return Array.from(byId.values());
        });
        const sampleIds = (documentSamples || []).map((sample) => sample.id);
        if (sampleIds.length) {
          setIsOpeningDocumentAnalysis(false);
          handleAnalysis(sampleIds, "individual");
          return;
        } else {
          fetchSamples();
          if (!cancelled) {
            setError(t("analysis.prepareNoSamples"));
          }
        }
      } catch (err) {
        if (!cancelled) {
          setError(translateApiError(err.message, language, t));
        }
      } finally {
        if (!cancelled) {
          setIsOpeningDocumentAnalysis(false);
        }
      }
    }

    openInitialDocumentAnalysis();
    return () => {
      cancelled = true;
    };
  }, [initialDocumentId, language, refreshKey, t]);

  useEffect(() => {
    if (!selectedDocumentId) {
      setDocumentPages([]);
      setSelectedPages([]);
      setPageInput("");
      setPageInputError("");
      setSelectedProjectId("");
      return undefined;
    }
    if (!isPrepareModalOpen) {
      return undefined;
    }

    let cancelled = false;
    setPrepareError("");
    setIsPrepareLoading(true);
    listDocumentPages(selectedDocumentId)
      .then((pages) => {
        if (cancelled) return;
        setDocumentPages(pages || []);
        setSelectedPages(
          (pages || [])
            .filter((page) => page.is_selected)
            .map((page) => Number(page.page_number)),
        );
        setPageInput(
          formatPageInput(
            (pages || [])
              .filter((page) => page.is_selected)
              .map((page) => Number(page.page_number)),
          ),
        );
        setPageInputError("");
      })
      .catch((err) => {
        if (!cancelled) {
          setPrepareError(translateApiError(err.message, language, t));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setIsPrepareLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [isPrepareModalOpen, selectedDocumentId, language, t]);

  useEffect(() => {
    if (!isPrepareModalOpen || !selectedDocumentId) {
      setPreparePdfUrl("");
      setPreparePdfError("");
      return undefined;
    }

    let cancelled = false;
    let objectUrl = "";
    setPreparePdfUrl("");
    setPreparePdfError("");
    getDocumentFileBlob(selectedDocumentId)
      .then((blob) => {
        objectUrl = URL.createObjectURL(blob);
        if (cancelled) {
          URL.revokeObjectURL(objectUrl);
          return;
        }
        setPreparePdfUrl(objectUrl);
      })
      .catch((err) => {
        if (!cancelled) {
          setPreparePdfError(translateApiError(err.message, language, t));
        }
      });

    return () => {
      cancelled = true;
      if (objectUrl) {
        URL.revokeObjectURL(objectUrl);
      }
    };
  }, [isPrepareModalOpen, selectedDocumentId, language, t]);

  useEffect(() => {
    setSelectedProjectId(selectedDocument?.project_id || "");
  }, [selectedDocument?.project_id, selectedDocumentId]);

  function setPreparedPages(pages) {
    const normalized = [...new Set((pages || []).map((page) => Number(page)).filter((page) => page > 0))]
      .sort((a, b) => a - b);
    setSelectedPages(normalized);
    setPageInput(formatPageInput(normalized));
    setPageInputError("");
  }

  function handlePageInputChange(value) {
    setPageInput(value);
    const result = parsePageInput(value, documentPages.length);
    setSelectedPages(result.pages);
    setPageInputError(result.errorKey ? t(result.errorKey, { max: documentPages.length }) : "");
  }

  async function handleCreateProject() {
    const name = newProjectName.trim();
    if (!name || isCreatingProject) {
      return;
    }
    setPrepareError("");
    setIsCreatingProject(true);
    try {
      const project = await createProject({ name, document_id: selectedDocumentId || null });
      setProjects((current) => {
        const withoutDuplicate = current.filter((item) => item.id !== project.id);
        return [project, ...withoutDuplicate];
      });
      setSelectedProjectId(project.id);
      setNewProjectName("");
      if (selectedDocumentId) {
        await updateDocument(selectedDocumentId, { project_id: project.id });
        setDocuments((current) =>
          current.map((document) =>
            document.id === selectedDocumentId
              ? { ...document, project_id: project.id, project_name: project.name }
              : document,
          ),
        );
      }
    } catch (err) {
      setPrepareError(translateApiError(err.message, language, t));
    } finally {
      setIsCreatingProject(false);
    }
  }

  function toggleSampleProjectFolder(projectId) {
    setExpandedSampleProjects((current) => ({
      ...current,
      [projectId]: !current[projectId],
    }));
  }

  async function handleCreateSampleProject(event) {
    event.preventDefault();
    const name = newSampleProjectName.trim();
    if (!name || isCreatingSampleProject) {
      return;
    }

    setSampleProjectError("");
    setIsCreatingSampleProject(true);
    try {
      const project = await createProject({ name });
      setProjects((current) => {
        const withoutDuplicate = current.filter((item) => item.id !== project.id);
        return [project, ...withoutDuplicate];
      });
      setExpandedSampleProjects((current) => ({
        ...current,
        [project.id]: true,
      }));
      setSampleGroupProjectId(project.id);
      setNewSampleProjectName("");
      setSampleProjectAction("");
    } catch (err) {
      setSampleProjectError(translateApiError(err.message, language, t));
    } finally {
      setIsCreatingSampleProject(false);
    }
  }

  async function handleCreateSampleGroup(event) {
    event.preventDefault();
    const name = newSampleGroupName.trim();
    if (!name || !sampleGroupProjectId || isCreatingSampleGroup || isAnalysing) {
      return;
    }

    setSampleProjectError("");
    setIsCreatingSampleGroup(true);
    try {
      const group = await createProjectSampleGroup({
        project_id: sampleGroupProjectId,
        name,
      });
      setSampleGroups((current) => {
        const withoutDuplicate = current.filter((item) => item.id !== group.id);
        return [...withoutDuplicate, group].sort((a, b) =>
          `${a.project_name || ""}${a.name}`.localeCompare(`${b.project_name || ""}${b.name}`),
        );
      });
      setExpandedSampleProjects((current) => ({
        ...current,
        [group.project_id]: true,
      }));
      setNewSampleGroupName("");
      setSampleProjectAction("");
    } catch (err) {
      setSampleProjectError(translateApiError(err.message, language, t));
    } finally {
      setIsCreatingSampleGroup(false);
    }
  }

  async function handleDeleteSampleProject(project) {
    if (!project?.id || deletingSampleProjectId || isAnalysing) {
      return;
    }
    const confirmed = window.confirm(t("analysis.deleteProjectFolderConfirm", { name: project.name }));
    if (!confirmed) {
      return;
    }

    setSampleProjectError("");
    setDeletingSampleProjectId(project.id);
    try {
      await deleteProject(project.id);
      const deletedGroupIds = sampleGroups
        .filter((group) => group.project_id === project.id)
        .map((group) => group.id);
      setProjects((current) => current.filter((item) => item.id !== project.id));
      setSampleGroups((current) => current.filter((group) => group.project_id !== project.id));
      setSamples((current) =>
        current.map((sample) => {
          const nextProjects = (sample.projects || []).filter((item) => item?.id !== project.id);
          const clearsDirectProject = sample.project_id === project.id;
          const clearsSampleGroup = deletedGroupIds.includes(sample.sample_group_id);
          if (!clearsDirectProject && !clearsSampleGroup && nextProjects.length === (sample.projects || []).length) {
            return sample;
          }
          return {
            ...sample,
            project_id: clearsDirectProject ? null : sample.project_id,
            project_name: clearsDirectProject ? null : sample.project_name,
            sample_group_id: clearsDirectProject || clearsSampleGroup ? null : sample.sample_group_id,
            sample_group_name: clearsDirectProject || clearsSampleGroup ? null : sample.sample_group_name,
            projects: nextProjects,
          };
        }),
      );
      setExpandedSampleProjects((current) => {
        const next = { ...current };
        delete next[project.id];
        return next;
      });
    } catch (err) {
      setSampleProjectError(translateApiError(err.message, language, t));
    } finally {
      setDeletingSampleProjectId("");
    }
  }

  async function handleDeleteSampleGroup(sampleGroup) {
    if (!sampleGroup?.groupId || deletingSampleGroupId || isAnalysing) {
      return;
    }
    const confirmed = window.confirm(t("analysis.deleteSampleGroupConfirm", { name: sampleGroup.name }));
    if (!confirmed) {
      return;
    }

    setSampleProjectError("");
    setDeletingSampleGroupId(sampleGroup.groupId);
    try {
      await deleteProjectSampleGroup(sampleGroup.groupId);
      setSampleGroups((current) => current.filter((group) => group.id !== sampleGroup.groupId));
      setSamples((current) =>
        current.map((sample) =>
          sample.sample_group_id === sampleGroup.groupId
            ? { ...sample, sample_group_id: null, sample_group_name: null }
            : sample,
        ),
      );
    } catch (err) {
      setSampleProjectError(translateApiError(err.message, language, t));
    } finally {
      setDeletingSampleGroupId("");
    }
  }

  async function moveSelectedSamplesTo(projectId, sampleGroupId = "") {
    if (!selected.length || !projectId || isMovingSamples || isAnalysing) {
      return;
    }

    setSampleProjectError("");
    setIsMovingSamples(true);
    try {
      const data = await updateSamplesProject({
        sample_ids: selected,
        project_id: projectId,
        sample_group_id: sampleGroupId || null,
      });
      setSamples(data || []);
      setExpandedSampleProjects((current) => ({
        ...current,
        [projectId]: true,
        __no_project__: false,
      }));
    } catch (err) {
      setSampleProjectError(translateApiError(err.message, language, t));
    } finally {
      setIsMovingSamples(false);
    }
  }

  async function handlePreparedProcessing() {
    if (!selectedDocumentId || !selectedPages.length || isPrepareLoading) {
      return;
    }
    setPrepareError("");
    setPrepareStatus(t("analysis.prepareProcessing"));
    setPrepareJob(null);
    try {
      const job = await processDocument(selectedDocumentId, {
        project_id: selectedProjectId || null,
        selected_pages: selectedPages,
      });
      setPrepareJob(job);
      setPrepareStatus(t("analysis.prepareQueued"));
      setDocuments((current) =>
        current.map((document) =>
          document.id === selectedDocumentId
            ? {
                ...document,
                project_id: selectedProjectId || null,
                project_name: selectedProjectName || null,
                selected_pages: selectedPages,
                status: "processing",
              }
            : document,
        ),
      );
    } catch (err) {
      setPrepareError(translateApiError(err.message, language, t));
      setPrepareStatus("");
    }
  }

  useEffect(() => {
    if (!prepareJob?.id || ["completed", "failed"].includes(prepareJob.status)) {
      return undefined;
    }

    const timer = window.setInterval(async () => {
      try {
        const nextJob = await getJob(prepareJob.id);
        setPrepareJob(nextJob);
        setPrepareStatus(
          translateJobMessage(nextJob.message, language, t) || t("analysis.prepareProcessing"),
        );
      } catch (err) {
        setPrepareError(translateApiError(err.message, language, t));
      }
    }, 1600);

    return () => window.clearInterval(timer);
  }, [prepareJob?.id, prepareJob?.status, language, t]);

  useEffect(() => {
    if (prepareJob?.status !== "completed" || !prepareJob.document_id) {
      return;
    }

    let cancelled = false;
    async function openDocumentAnalysis() {
      setPrepareStatus(t("analysis.prepareCompleted"));
      try {
        const documentSamples = await listDocumentSamples(prepareJob.document_id);
        if (cancelled) return;
        setSamples((current) => {
          const byId = new Map(current.map((sample) => [sample.id, sample]));
          (documentSamples || []).forEach((sample) => byId.set(sample.id, sample));
          return Array.from(byId.values());
        });
        const sampleIds = (documentSamples || []).map((sample) => sample.id);
        if (sampleIds.length) {
          setIsPrepareModalOpen(false);
          await handleAnalysis(sampleIds, analysisViewMode);
        } else {
          setPrepareError(t("analysis.prepareNoSamples"));
          await fetchSamples();
        }
      } catch (err) {
        if (!cancelled) {
          setPrepareError(translateApiError(err.message, language, t));
        }
      }
    }

    openDocumentAnalysis();
    return () => {
      cancelled = true;
    };
  }, [prepareJob?.status, prepareJob?.document_id]);

  useEffect(() => {
    if (prepareJob?.status === "failed") {
      setPrepareError(prepareJob.error || t("phase.failed.body"));
      setPrepareStatus("");
    }
  }, [prepareJob?.status, prepareJob?.error, t]);

  function toggleSample(sampleId) {
    setSelected((current) => {
      if (current.includes(sampleId)) {
        return current.filter((id) => id !== sampleId);
      }
      return [...current, sampleId];
    });
  }

  function applyUpdatedSampleName(updatedSample) {
    setSamples((current) =>
      current.map((sample) =>
        sample.id === updatedSample.id ? { ...sample, ...updatedSample } : sample,
      ),
    );
    setAnalysis((current) =>
      current
        ? {
            ...current,
            samples: (current.samples || []).map((sample) =>
              sample.sample_id === updatedSample.id
                ? { ...sample, display_name: updatedSample.display_name }
                : sample,
            ),
          }
        : current,
    );
    setParameterData((current) =>
      current
        ? {
            ...current,
            samples: (current.samples || []).map((sample) =>
              sample.sample_id === updatedSample.id
                ? { ...sample, display_name: updatedSample.display_name }
                : sample,
            ),
            scored_parameters: (current.scored_parameters || []).map((row) =>
              row.sample_id === updatedSample.id
                ? { ...row, display_name: updatedSample.display_name }
                : row,
            ),
            raw_parameters: (current.raw_parameters || []).map((row) =>
              row.sample_id === updatedSample.id
                ? { ...row, display_name: updatedSample.display_name }
                : row,
            ),
          }
        : current,
    );
  }

  function openSampleRename(sample) {
    setEditingSample(sample);
    setSampleRenameDraft(sample.display_name || "");
    setSampleRenameError("");
  }

  function closeSampleRename() {
    if (isRenamingSample) return;
    setEditingSample(null);
    setSampleRenameDraft("");
    setSampleRenameError("");
  }

  async function handleSampleRename(event) {
    event.preventDefault();
    if (!editingSample || isRenamingSample) {
      return;
    }

    const nextName = sampleRenameDraft.trim();
    if (!nextName) {
      setSampleRenameError(t("analysis.sampleNameRequired"));
      return;
    }
    if (nextName.length > 180) {
      setSampleRenameError(t("analysis.sampleNameTooLong"));
      return;
    }

    setIsRenamingSample(true);
    setSampleRenameError("");
    try {
      const updatedSample = await updateSample(editingSample.id, { display_name: nextName });
      applyUpdatedSampleName(updatedSample);
      setEditingSample(null);
      setSampleRenameDraft("");
    } catch (err) {
      setSampleRenameError(translateApiError(err.message, language, t));
    } finally {
      setIsRenamingSample(false);
    }
  }

  async function handleDeletePickerSample(sampleId) {
    setDeletingPickerSampleId(sampleId);
    try {
      await deleteSample(sampleId);
      await fetchSamples();
    } catch (err) {
      // sample stays visible; user can retry
    } finally {
      setDeletingPickerSampleId("");
    }
  }

  // Fetch the scores and values for these samples and shape them for the
  // dashboard (labelled, and averaged in average mode).
  async function loadAnalysisBundle(requestedSampleIds, mode) {
    const [rawData, rawDetails] = await withTimeout(
      Promise.all([
        runAnalysis(requestedSampleIds),
        getAnalysisData(requestedSampleIds),
      ]),
      20000,
      t("analysis.loadingTimedOut"),
    );
    const sampleMetaById = new Map(samples.map((sample) => [sample.id, sample]));
    const requestedSampleMeta = requestedSampleIds
      .map((sampleId) => sampleMetaById.get(sampleId))
      .filter(Boolean);
    // Average mode still labels the individual samples: the score panel lists
    // them behind the averaged score.
    const labelledAnalysis = decorateAnalysisLabels(rawData, rawDetails, sampleMetaById);
    const { data, details } =
      mode === "average"
        ? buildAverageAnalysis(
            labelledAnalysis.data,
            labelledAnalysis.details,
            requestedSampleIds,
            t,
            getAggregateAnalysisLabel(requestedSampleMeta, requestedSampleIds, t),
          )
        : labelledAnalysis;
    const targets =
      data.targets && data.targets.length
        ? data.targets
        : data.samples?.[0]
          ? Object.keys(data.samples[0].scores || {})
          : [];
    return { data, details, targets };
  }

  // After a value correction: reload in place, keeping the open score panel,
  // tab and selected target, instead of handleAnalysis's full reset. Errors
  // go back to the caller (the correction form shows them).
  async function refreshAnalysis() {
    if (!analysisSampleIds.length) {
      return;
    }
    const { data, details } = await loadAnalysisBundle(analysisSampleIds, activeAnalysisMode);
    setAnalysis(data);
    setParameterData(details);
  }

  // Saves the account's norm changes, then re-scores the open analysis with
  // them. A refused change throws (the editor shows it) and saves nothing.
  async function applyNormOverrides(next) {
    let saved;
    try {
      saved = await saveNorms(overridesForApi(next));
    } catch (err) {
      throw new Error(translateApiError(err.message, language, t));
    }
    setNormOverrides(fromSavedNorms(saved));
    await refreshAnalysis();
  }

  // Same as applyNormOverrides, with the norms read from an uploaded template.
  async function uploadNormTemplateFile(file) {
    let saved;
    try {
      saved = await uploadNormTemplate(file);
    } catch (err) {
      throw new Error(translateApiError(err.message, language, t));
    }
    setNormOverrides(fromSavedNorms(saved));
    await refreshAnalysis();
  }

  useEffect(() => {
    let cancelled = false;
    getSavedNorms()
      .then((rows) => {
        if (!cancelled) {
          setNormOverrides(fromSavedNorms(rows));
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(translateApiError(err.message, language, t));
        }
      });
    return () => {
      cancelled = true;
    };
  }, [language, t]);

  async function handleAnalysis(sampleIds = selected, mode = analysisViewMode) {
    const requestedSampleIds = [...new Set(sampleIds)].filter(Boolean);
    if (!requestedSampleIds.length || isAnalysing) {
      return;
    }
    const nextAnalysisMode = mode === "average" ? "average" : "individual";
    setError("");
    setIsOpeningDocumentAnalysis(false);
    setIsAnalysing(true);
    setAnalysis(null);
    setAnalysisSampleIds([]);
    setAnalysisTargets([]);
    setSelectedTarget("");
    setDistanceData(null);
    setDistanceError("");
    setParameterData(null);
    setSelectedParameter("");
    setParameterQuery("");
    setRawQuery("");
    try {
      const { data, details, targets } = await loadAnalysisBundle(requestedSampleIds, nextAnalysisMode);
      setError("");
      setAnalysis(data);
      setParameterData(details);
      setSelectedParameter(details.parameters?.[0] || "");
      setSelected(requestedSampleIds);
      setAnalysisSampleIds(requestedSampleIds);
      setAnalysisTargets(targets);
      setSelectedTarget(targets[0] || "");
      setAnalysisViewMode(nextAnalysisMode);
      setActiveAnalysisMode(nextAnalysisMode);
      setDistanceData(null);
      setDistanceError("");
      setIsPickerOpen(false);
      rememberRecentAnalysis(requestedSampleIds, nextAnalysisMode);
    } catch (err) {
      setError(translateApiError(err.message, language, t));
    } finally {
      setIsAnalysing(false);
    }
  }

  useEffect(() => {
    if (!analysisSampleIds.length || !selectedTarget) {
      setDistanceData(null);
      setDistanceError("");
      setDistanceLoading(false);
      return;
    }

    setDistanceError("");
    setDistanceLoading(true);
    runAnalysisDistance(analysisSampleIds, selectedTarget)
      .then(setDistanceData)
      .catch((err) => setDistanceError(translateApiError(err.message, language, t)))
      .finally(() => setDistanceLoading(false));
  }, [activeAnalysisMode, analysisSampleKey, language, normOverridesKey, selectedTarget, t]);

  const isAnalysisBusy = isAnalysing || isOpeningDocumentAnalysis;
  const isSampleProjectDialogOpen =
    sampleProjectAction === "project" || sampleProjectAction.startsWith("sampleGroup:");
  const isSampleGroupDialogOpen = sampleProjectAction.startsWith("sampleGroup:");
  const sampleGroupProjectName =
    sampleProjectGroups.find((group) => group.id === sampleGroupProjectId)?.name || "";

  function closeSampleProjectDialog() {
    if (isCreatingSampleProject || isCreatingSampleGroup) {
      return;
    }
    setSampleProjectAction("");
    setNewSampleProjectName("");
    setNewSampleGroupName("");
    setSampleProjectError("");
  }

  useEffect(() => {
    if (!initialDocumentId || !isAnalysisBusy) {
      return undefined;
    }

    const timer = window.setTimeout(() => {
      setIsOpeningDocumentAnalysis(false);
      setIsAnalysing(false);
      setError(t("analysis.openingTimedOut"));
    }, 30000);

    return () => window.clearTimeout(timer);
  }, [initialDocumentId, isAnalysisBusy, t]);

  return (
    <section className="page-grid analyse-grid">
      <div className="upload-studio-header page-header">
        <div>
          <h1>{t("analysis.heroTitle")}</h1>
          <p>{t("analysis.heroBody")}</p>
        </div>
        <PageHelp language={language} steps={getStepsForPage("analyse")} t={t} />
      </div>

      <div className={isAnalysisBusy ? "panel analysis-results is-loading" : "panel analysis-results"}>
        {(analysis || isAnalysisBusy) && (
          <div className="analysis-header analysis-header-compact">
            <div>
              <span className="eyebrow">{t("analysis.results")}</span>
              {isAnalysisBusy && <p className="muted">{t("analysis.loadingAnalysis")}</p>}
            </div>
          </div>
        )}
        {error && <p className="error-text">{error}</p>}
        {isAnalysisBusy && (
          <div className="analysis-loading-card" role="status" aria-live="polite">
            <span className="pipeline-spinner analysis-loader" aria-hidden="true" />
            <div>
              <strong>{t("analysis.loadingAnalysisTitle")}</strong>
              <p className="muted">{t("analysis.loadingAnalysisBody")}</p>
            </div>
          </div>
        )}
        {analysis && !analysis.samples.length && (
          <p className="muted">{t("analysis.noScores")}</p>
        )}
        {!analysis && !isAnalysisBusy && !initialDocumentId && (
          <AnalysisLandingPanel
            onRenameSample={openSampleRename}
            language={language}
            grainSizeBySample={grainSizeBySample}
            sampleProjectGroups={sampleProjectGroups}
            expandedSampleProjects={expandedSampleProjects}
            sampleSearch={sampleSearch}
            isLoading={isLoading}
            isAnalysing={isAnalysing}
            isCreatingSampleProject={isCreatingSampleProject}
            isCreatingSampleGroup={isCreatingSampleGroup}
            isMovingSamples={isMovingSamples}
            deletingSampleProjectId={deletingSampleProjectId}
            deletingSampleGroupId={deletingSampleGroupId}
            analysisViewMode={analysisViewMode}
            sampleProjectError={sampleProjectError}
            selected={selected}
            recentAnalyses={visibleRecentAnalyses}
            recentSamples={recentSamples}
            t={t}
            onAnalysisViewModeChange={setAnalysisViewMode}
            onSampleGroupProjectChange={setSampleGroupProjectId}
            onSampleProjectActionChange={setSampleProjectAction}
            onSearch={setSampleSearch}
            onRefresh={fetchSamples}
            onToggleSample={toggleSample}
            onToggleProject={toggleSampleProjectFolder}
            onMoveSelected={moveSelectedSamplesTo}
            onDeleteProject={handleDeleteSampleProject}
            onDeleteSampleGroup={handleDeleteSampleGroup}
            onOpen={(sampleIds, mode) => handleAnalysis(sampleIds, mode)}
          />
        )}
        {!analysis && !isAnalysisBusy && initialDocumentId && (
          <div className="analysis-loading-card">
            <div>
              <strong>{t("analysis.noActive")}</strong>
              <p className="muted">{t("analysis.openingFallback")}</p>
            </div>
            <button className="secondary-action inline" type="button" onClick={() => setIsPickerOpen(true)}>
              {t("analysis.chooseSamples")}
            </button>
          </div>
        )}
        {!!analysis?.samples.length && (
          <AnalyticsDashboard
            analysis={analysis}
            targets={analysisTargets}
            colors={analysisColors}
            selectedTarget={selectedTarget}
            onTargetSelect={setSelectedTarget}
            distanceData={distanceData}
            distanceLoading={distanceLoading}
            distanceError={distanceError}
            parameterData={parameterData}
            selectedParameter={selectedParameter}
            onParameterSelect={setSelectedParameter}
            parameterQuery={parameterQuery}
            onParameterQuery={setParameterQuery}
            rawQuery={rawQuery}
            onRawQuery={setRawQuery}
            language={language}
            t={t}
            onChooseSamples={() => setIsPickerOpen(true)}
            onRenameSample={(sample) =>
              openSampleRename({ id: sample.sample_id, display_name: sample.display_name })
            }
            onCorrectionChange={() => refreshAnalysis()}
            normOverrides={normOverrides}
            onApplyNormOverrides={applyNormOverrides}
            onUploadNormTemplate={uploadNormTemplateFile}
          />
        )}
      </div>

      {isPickerOpen && (
        <div className="modal-backdrop sample-picker-backdrop" role="presentation">
          <div className="modal-card modal-wide sample-picker-modal" role="dialog" aria-modal="true">
            <div className="sample-picker-topbar">
              <input
                className="sample-search"
                value={sampleSearch}
                onChange={(event) => setSampleSearch(event.target.value)}
                placeholder={t("analysis.searchSamples")}
              />
              <div className="analysis-mode-toggle" role="group" aria-label={t("analysis.modeLabel")}>
                <button
                  className={analysisViewMode === "individual" ? "active" : ""}
                  type="button"
                  onClick={() => setAnalysisViewMode("individual")}
                  disabled={isAnalysing}
                >
                  {t("analysis.modeIndividual")}
                </button>
                <button
                  className={analysisViewMode === "average" ? "active" : ""}
                  type="button"
                  onClick={() => setAnalysisViewMode("average")}
                  disabled={isAnalysing}
                >
                  {t("analysis.modeAverage")}
                </button>
              </div>
              <button
                className="icon-action sample-project-icon-action"
                type="button"
                onClick={() => setSampleProjectAction("project")}
                disabled={isCreatingSampleProject || isAnalysing}
                aria-label={t("analysis.createProjectFolder")}
                title={t("analysis.createProjectFolder")}
              >
                <Icon name="files" />
              </button>
              <button
                aria-label={t("analysis.refreshSamples")}
                className="icon-action"
                type="button"
                onClick={fetchSamples}
                disabled={isLoading || isAnalysing}
                title={t("analysis.refreshSamples")}
              >
                <Icon name="refresh" />
              </button>
              <button
                className="ghost-action"
                type="button"
                onClick={() => setIsPickerOpen(false)}
                disabled={isAnalysing}
              >
                {t("common.close")}
              </button>
            </div>
            <div className="sample-picker-status">
              <span>{formatSampleCount(selected.length, language)} {t("common.selected").toLowerCase()}</span>
              <small>
                {analysisViewMode === "average"
                  ? t("analysis.averageModeHint")
                  : `${filteredSamples.length} / ${samples.length}`}
              </small>
              {selectedWithoutGrainSize > 0 && (
                <small className="grain-size-hint">
                  <Icon name="warning" />
                  {t("transparency.grainSize.selected", { count: selectedWithoutGrainSize })}
                </small>
              )}
            </div>
            {sampleProjectError && <p className="error-text compact-error">{sampleProjectError}</p>}
            <div className="modal-sample-list sample-project-folders">
              {sampleProjectGroups.map((group) => {
                const isExpanded = Boolean(expandedSampleProjects[group.id]);
                const selectedInGroup = group.samples.filter((sample) => selected.includes(sample.id)).length;
                return (
                  <section
                    className={isExpanded ? "sample-project-folder is-expanded" : "sample-project-folder"}
                    key={group.id}
                  >
                    <button
                      className={isExpanded ? "sample-project-folder-button expanded" : "sample-project-folder-button"}
                      type="button"
                      onClick={() => toggleSampleProjectFolder(group.id)}
                      disabled={isAnalysing}
                    >
                      <span className="sample-project-title">
                        <span className="sample-project-icon" aria-hidden="true">
                          <Icon name="files" />
                        </span>
                        <span>
                          <strong>{group.name}</strong>
                          <small>{formatSampleCount(group.samples.length, language)}</small>
                        </span>
                      </span>
                      <span className="sample-project-meta">
                        {selectedInGroup > 0 && (
                          <span>{formatSampleCount(selectedInGroup, language)} {t("common.selected").toLowerCase()}</span>
                        )}
                        {!group.isFallback && (
                          <span
                            className="sample-project-row-actions"
                            onClick={(event) => event.stopPropagation()}
                          >
                            <button
                              className="icon-action sample-project-icon-action sample-flask-action"
                              type="button"
                              onClick={() => {
                                setSampleGroupProjectId(group.id);
                                setSampleProjectAction((current) =>
                                  current === `sampleGroup:${group.id}` ? "" : `sampleGroup:${group.id}`,
                                );
                              }}
                              disabled={isCreatingSampleGroup || isAnalysing}
                              aria-label={t("analysis.createSampleGroup")}
                              title={t("analysis.createSampleGroup")}
                            >
                              <Icon name="flask" />
                            </button>
                          </span>
                        )}
                        <span className="sample-project-chevron" aria-hidden="true">&gt;</span>
                      </span>
                    </button>
                    {!group.isFallback && selected.length > 0 && (
                      <div className="sample-project-destination-actions">
                        <button
                          className="secondary-action inline compact-action"
                          type="button"
                          onClick={() => moveSelectedSamplesTo(group.id, "")}
                          disabled={isMovingSamples || isAnalysing}
                        >
                          {isMovingSamples ? t("analysis.movingSamples") : t("analysis.moveHere")}
                        </button>
                      </div>
                    )}
                    {isExpanded && (
                      <div className="sample-project-subgroups">
                        {(group.isFallback
                          ? [{ id: `${group.id}:samples`, name: "", samples: group.samples }]
                          : group.sampleGroups.filter((sampleGroup) => sampleGroup.samples.length || !sampleGroup.isFallback)
                        ).map((sampleGroup) => (
                          <section className="sample-subproject" key={`${group.id}-${sampleGroup.id}`}>
                            {!group.isFallback && (
                              <div className="sample-subproject-heading">
                                <span>
                                  <strong>{sampleGroup.name}</strong>
                                  <small>{formatSampleCount(sampleGroup.samples.length, language)}</small>
                                </span>
                                {selected.length > 0 && !sampleGroup.isFallback && (
                                  <button
                                    className="secondary-action inline compact-action"
                                    type="button"
                                    onClick={() => moveSelectedSamplesTo(group.id, sampleGroup.groupId)}
                                    disabled={isMovingSamples || isAnalysing}
                                  >
                                    {isMovingSamples ? t("analysis.movingSamples") : t("analysis.moveHere")}
                                  </button>
                                )}
                              </div>
                            )}
                            <div className="sample-card-grid sample-project-samples">
                              {sampleGroup.samples.map((sample) => (
                                <div
                                  className={`${selected.includes(sample.id) ? "sample-card active" : "sample-card"}${
                                    isAnalysing ? " is-disabled" : ""
                                  }`}
                                  key={`${group.id}-${sampleGroup.id}-${sample.id}`}
                                >
                                  <button
                                    className="sample-card-select"
                                    type="button"
                                    onClick={() => toggleSample(sample.id)}
                                    disabled={isAnalysing}
                                  >
                                    <span className="sample-card-copy">
                                      <strong title={sample.display_name}>
                                        {truncateEnd(sample.display_name, UI_TEXT_LIMITS.cardTitle)}
                                      </strong>
                                      <GrainSizeHint status={grainSizeBySample[sample.id]} t={t} />
                                    </span>
                                  </button>
                                  <span className="sample-card-mini-actions">
                                    <button
                                      className="sample-card-edit"
                                      type="button"
                                      onClick={() => openSampleRename(sample)}
                                      disabled={isAnalysing}
                                      aria-label={t("analysis.renameSample")}
                                      title={t("analysis.renameSample")}
                                    >
                                      <Icon name="edit" />
                                    </button>
                                    <button
                                      className="sample-card-delete"
                                      type="button"
                                      onClick={() => handleDeletePickerSample(sample.id)}
                                      disabled={isAnalysing || deletingPickerSampleId === sample.id}
                                      aria-label={t("analysis.deleteSample")}
                                      title={t("analysis.deleteSample")}
                                    >
                                      <Icon name="trash" />
                                    </button>
                                  </span>
                                  <span className="sample-check" aria-hidden="true" />
                                </div>
                              ))}
                              {!sampleGroup.samples.length && (
                                <p className="muted sample-project-empty">{t("analysis.emptySampleGroup")}</p>
                              )}
                            </div>
                          </section>
                        ))}
                        {!group.samples.length && (group.isFallback || !group.sampleGroups.some((sampleGroup) => !sampleGroup.isFallback)) && (
                          <p className="muted sample-project-empty">{t("analysis.emptyProjectFolder")}</p>
                        )}
                      </div>
                    )}
                  </section>
                );
              })}
              {!filteredSamples.length && !isLoading && !sampleProjectGroups.length && (
                <p className="muted">{t("analysis.noProcessedSamples")}</p>
              )}
              {isLoading && <p className="muted">{t("analysis.loadingSamples")}</p>}
            </div>
            {error && <p className="error-text">{error}</p>}
            <div className="modal-actions inline-actions">
              <button
                className="secondary-action inline"
                type="button"
                onClick={() => setIsPickerOpen(false)}
                disabled={isAnalysing}
              >
                {t("common.close")}
              </button>
              <button
                className="primary-action inline loading-action"
                type="button"
                onClick={() => handleAnalysis(selected, analysisViewMode)}
                disabled={!selected.length || isAnalysing}
              >
                {isAnalysing && <span className="button-spinner" aria-hidden="true" />}
                {isAnalysing
                  ? t("analysis.loadingAnalysis")
                  : analysisViewMode === "average"
                    ? t("analysis.startAverage")
                    : t("analysis.start")}
              </button>
            </div>
          </div>
        </div>
      )}

      {isSampleProjectDialogOpen && (
        <div className="modal-backdrop sample-project-dialog-backdrop" role="presentation">
          <form
            className="modal-card sample-project-dialog"
            role="dialog"
            aria-modal="true"
            onSubmit={isSampleGroupDialogOpen ? handleCreateSampleGroup : handleCreateSampleProject}
          >
            <div className="modal-header">
              <div>
                <span className="eyebrow">
                  {isSampleGroupDialogOpen ? t("analysis.createSampleGroup") : t("analysis.createProjectFolder")}
                </span>
                <h3>
                  {isSampleGroupDialogOpen
                    ? t("analysis.newSampleGroupPlaceholder")
                    : t("analysis.newProjectFolderPlaceholder")}
                </h3>
                {isSampleGroupDialogOpen && sampleGroupProjectName && (
                  <p className="muted">{sampleGroupProjectName}</p>
                )}
              </div>
              <button
                className="ghost-action"
                type="button"
                onClick={closeSampleProjectDialog}
                disabled={isCreatingSampleProject || isCreatingSampleGroup}
              >
                {t("common.close")}
              </button>
            </div>
            <div className="sample-project-dialog-form">
              <input
                className="sample-project-input"
                autoFocus
                value={isSampleGroupDialogOpen ? newSampleGroupName : newSampleProjectName}
                onChange={(event) => {
                  if (isSampleGroupDialogOpen) {
                    setNewSampleGroupName(event.target.value);
                    return;
                  }
                  setNewSampleProjectName(event.target.value);
                }}
                placeholder={
                  isSampleGroupDialogOpen
                    ? t("analysis.newSampleGroupPlaceholder")
                    : t("analysis.newProjectFolderPlaceholder")
                }
                disabled={
                  isSampleGroupDialogOpen
                    ? isCreatingSampleGroup || isAnalysing
                    : isCreatingSampleProject || isAnalysing
                }
              />
              {sampleProjectError && <p className="error-text compact-error">{sampleProjectError}</p>}
            </div>
            <div className="modal-actions inline-actions">
              <button
                className="secondary-action inline"
                type="button"
                onClick={closeSampleProjectDialog}
                disabled={isCreatingSampleProject || isCreatingSampleGroup}
              >
                {t("common.close")}
              </button>
              <button
                className="primary-action inline"
                type="submit"
                disabled={
                  isSampleGroupDialogOpen
                    ? !newSampleGroupName.trim() || !sampleGroupProjectId || isCreatingSampleGroup || isAnalysing
                    : !newSampleProjectName.trim() || isCreatingSampleProject || isAnalysing
                }
              >
                {isSampleGroupDialogOpen
                  ? isCreatingSampleGroup
                    ? t("admin.saving")
                    : t("analysis.createSampleGroup")
                  : isCreatingSampleProject
                    ? t("admin.saving")
                    : t("analysis.createProjectFolder")}
              </button>
            </div>
          </form>
        </div>
      )}

      {editingSample && (
        <div className="modal-backdrop sample-name-backdrop" role="presentation">
          <form
            className="modal-card sample-rename-modal"
            role="dialog"
            aria-modal="true"
            onSubmit={handleSampleRename}
          >
            <div className="modal-header">
              <div>
                <h3>{t("analysis.renameSample")}</h3>
                <p className="muted">{t("analysis.renameSampleBody")}</p>
              </div>
              <button
                className="ghost-action"
                type="button"
                onClick={closeSampleRename}
                disabled={isRenamingSample}
              >
                {t("common.close")}
              </button>
            </div>
            <label className="field-label">
              {t("analysis.sampleName")}
              <input
                value={sampleRenameDraft}
                onChange={(event) => setSampleRenameDraft(event.target.value)}
                maxLength={180}
                autoFocus
              />
            </label>
            {sampleRenameError && <p className="error-text">{sampleRenameError}</p>}
            <div className="modal-actions inline-actions">
              <button
                className="secondary-action inline"
                type="button"
                onClick={closeSampleRename}
                disabled={isRenamingSample}
              >
                {t("common.close")}
              </button>
              <button
                className="primary-action inline"
                type="submit"
                disabled={isRenamingSample || !sampleRenameDraft.trim()}
              >
                {isRenamingSample ? t("admin.saving") : t("analysis.saveSampleName")}
              </button>
            </div>
          </form>
        </div>
      )}
    </section>
  );
}

// A chip on a sample card when lutum, silt and sand are all present, otherwise
// one quiet warning line; the tooltip says what that means for the scores.
// Nothing is shown while the status has not loaded.
function GrainSizeHint({ status, t }) {
  if (status?.complete) {
    return (
      <small className="sample-grain-chip" title={t("transparency.grainSize.completeLong")}>
        <Icon name="check" />
        {t("transparency.grainSize.complete")}
      </small>
    );
  }
  const hint = describeGrainSize(status, t);
  if (!hint) {
    return null;
  }
  return (
    <small className="grain-size-hint" title={hint.long}>
      <Icon name="warning" />
      {hint.short}
    </small>
  );
}

function AnalysisLandingPanel({
  language,
  grainSizeBySample = {},
  sampleProjectGroups,
  expandedSampleProjects,
  sampleSearch,
  isLoading,
  isAnalysing,
  isCreatingSampleProject,
  isCreatingSampleGroup,
  isMovingSamples,
  deletingSampleProjectId,
  deletingSampleGroupId,
  analysisViewMode,
  sampleProjectError,
  selected,
  recentAnalyses,
  recentSamples,
  t,
  onAnalysisViewModeChange,
  onSampleGroupProjectChange,
  onSampleProjectActionChange,
  onSearch,
  onRefresh,
  onToggleSample,
  onToggleProject,
  onMoveSelected,
  onDeleteProject,
  onDeleteSampleGroup,
  onRenameSample,
  onOpen,
}) {
  // The project whose pairing panel is open ({ id, name }), or null.
  const [pairingProject, setPairingProject] = useState(null);
  // sample id currently being deleted
  const [deletingSampleId, setDeletingSampleId] = useState("");
  // drag-and-drop
  const [draggingSampleId, setDraggingSampleId] = useState("");
  const [dragOverTargetId, setDragOverTargetId] = useState("");

  async function handleDeleteSample(sampleId) {
    setDeletingSampleId(sampleId);
    try {
      await deleteSample(sampleId);
      onRefresh();
    } catch (err) {
      // sample stays visible; user can retry
    } finally {
      setDeletingSampleId("");
    }
  }

  async function handleDrop(e, targetProjectId, targetSampleGroupId) {
    e.preventDefault();
    setDragOverTargetId("");
    const sampleId = e.dataTransfer.getData("sampleId");
    if (!sampleId || !targetProjectId) return;
    try {
      await updateSamplesProject({
        sample_ids: [sampleId],
        project_id: targetProjectId,
        sample_group_id: targetSampleGroupId || null,
      });
      onRefresh();
    } catch (err) {
      // ignore; visual state clears anyway
    }
  }

  return (
    <div className="analysis-landing">
      <div className="analysis-project-panel">
        <div className="recent-analysis-heading">
          <div>
            <span className="eyebrow">{t("analysis.projectsEyebrow")}</span>
            <h2>{t("analysis.projectsTitle")}</h2>
            <p className="muted">{t("analysis.projectsBody")}</p>
          </div>
          <div className="analysis-project-heading-actions">
            <div className="analysis-mode-toggle" role="group" aria-label={t("analysis.modeLabel")}>
              <button
                className={analysisViewMode === "individual" ? "active" : ""}
                type="button"
                onClick={() => onAnalysisViewModeChange("individual")}
                disabled={isAnalysing}
              >
                {t("analysis.modeIndividual")}
              </button>
              <button
                className={analysisViewMode === "average" ? "active" : ""}
                type="button"
                onClick={() => onAnalysisViewModeChange("average")}
                disabled={isAnalysing}
              >
                {t("analysis.modeAverage")}
              </button>
            </div>
            <button
              className="icon-action sample-project-icon-action"
              type="button"
              onClick={() => onSampleProjectActionChange("project")}
              disabled={isCreatingSampleProject || isAnalysing}
              aria-label={t("analysis.createProjectFolder")}
              title={t("analysis.createProjectFolder")}
            >
              <Icon name="files" />
            </button>
            <button
              className="primary-action inline"
              type="button"
              onClick={() => onOpen(selected, analysisViewMode)}
              disabled={!selected.length || isAnalysing}
            >
              {t("analysis.analyseSelection", { count: selected.length })}
            </button>
          </div>
        </div>
        <div className="analysis-project-controls">
          <input
            className="sample-search"
            value={sampleSearch}
            onChange={(event) => onSearch(event.target.value)}
            placeholder={t("analysis.searchSamples")}
          />
          <button
            aria-label={t("analysis.refreshSamples")}
            className="icon-action"
            type="button"
            onClick={onRefresh}
            disabled={isLoading || isAnalysing}
            title={t("analysis.refreshSamples")}
          >
            <Icon name="refresh" />
          </button>
        </div>
        {sampleProjectError && <p className="error-text compact-error">{sampleProjectError}</p>}
        <div className="analysis-project-folders">
          {sampleProjectGroups.map((group) => {
            const isExpanded = Boolean(expandedSampleProjects[group.id]);
            const canAnalyseProject = group.samples.length > 0 && !isAnalysing;
            const conflictCount = group.samples.filter((sample) => sample.merge_status === "pairing_conflict").length;
            return (
              <section
                className={isExpanded ? "sample-project-folder is-expanded" : "sample-project-folder"}
                key={group.id}
              >
                <div className="analysis-project-folder-head">
                  <button
                    className={isExpanded ? "sample-project-folder-button expanded" : "sample-project-folder-button"}
                    type="button"
                    onClick={() => onToggleProject(group.id)}
                    disabled={isAnalysing}
                  >
                    <span className="sample-project-title">
                      <span className="sample-project-icon" aria-hidden="true">
                        <Icon name="files" />
                      </span>
                      <span>
                        <strong>{group.name}</strong>
                        <small>{formatSampleCount(group.samples.length, language)}</small>
                      </span>
                    </span>
                    <span className="sample-project-meta">
                      {!group.isFallback && selected.length > 0 && (
                        <span>{formatSampleCount(selected.filter((id) => group.samples.some((sample) => sample.id === id)).length, language)} {t("common.selected").toLowerCase()}</span>
                      )}
                      <span className="sample-project-chevron" aria-hidden="true">&gt;</span>
                    </span>
                  </button>
                  {!group.isFallback && (
                    <button
                      className="icon-action sample-project-icon-action sample-flask-action"
                      type="button"
                      onClick={() => {
                        onSampleGroupProjectChange(group.id);
                        onSampleProjectActionChange((current) =>
                          current === `sampleGroup:${group.id}` ? "" : `sampleGroup:${group.id}`,
                        );
                      }}
                      disabled={isCreatingSampleGroup || isAnalysing}
                      aria-label={t("analysis.createSampleGroup")}
                      title={t("analysis.createSampleGroup")}
                    >
                      <Icon name="flask" />
                    </button>
                  )}
                  {!group.isFallback && group.canDelete && (
                    <button
                      className="icon-action sample-project-icon-action sample-delete-action"
                      type="button"
                      onClick={() => onDeleteProject(group)}
                      disabled={Boolean(deletingSampleProjectId) || isAnalysing}
                      aria-label={t("analysis.deleteProjectFolder")}
                      title={t("analysis.deleteProjectFolder")}
                    >
                      <Icon name="trash" />
                    </button>
                  )}
                  {!group.isFallback && (isExpanded || conflictCount > 0) && (
                    <span className="sample-project-pair-action">
                      <button
                        className={conflictCount > 0
                          ? "secondary-action inline compact-action pairing-attention"
                          : "secondary-action inline compact-action"}
                        type="button"
                        onClick={() => setPairingProject({ id: group.id, name: group.name })}
                        disabled={isAnalysing}
                        title={conflictCount > 0 ? t("pairing.conflictHint") : t("pairing.open")}
                      >
                        {conflictCount > 0 && <Icon name="warning" />}
                        {conflictCount > 0 ? t("pairing.openConflicts") : t("pairing.open")}
                      </button>
                    </span>
                  )}
                  <button
                    className="secondary-action inline"
                    type="button"
                    onClick={() => onOpen(group.samples.map((sample) => sample.id), analysisViewMode)}
                    disabled={!canAnalyseProject}
                  >
                    {t("analysis.analyseProject")}
                  </button>
                </div>
                {isExpanded && (
                  <div className="sample-project-subgroups">
                    {(group.isFallback
                      ? [{ id: `${group.id}:samples`, name: "", samples: group.samples }]
                      : group.sampleGroups.filter((sampleGroup) => sampleGroup.samples.length || !sampleGroup.isFallback)
                    ).map((sampleGroup) => {
                      const sampleIds = sampleGroup.samples.map((sample) => sample.id);
                      return (
                        <section
                          className={[
                            "sample-subproject",
                            dragOverTargetId === `${group.id}:${sampleGroup.id}` ? "drag-over" : "",
                          ].filter(Boolean).join(" ")}
                          key={`${group.id}-${sampleGroup.id}`}
                          onDragOver={(e) => { e.preventDefault(); setDragOverTargetId(`${group.id}:${sampleGroup.id}`); }}
                          onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setDragOverTargetId(""); }}
                          onDrop={(e) => handleDrop(e, group.id, sampleGroup.groupId)}
                        >
                          {!group.isFallback && (
                            <div className="sample-subproject-heading">
                              <span>
                                <strong>{sampleGroup.name}</strong>
                                <small>{formatSampleCount(sampleGroup.samples.length, language)}</small>
                              </span>
                              <div className="sample-subproject-actions">
                                <button
                                  className="secondary-action inline compact-action"
                                  type="button"
                                  onClick={() => onOpen(sampleIds, analysisViewMode)}
                                  disabled={!sampleIds.length || isAnalysing}
                                >
                                  {t("analysis.analyseSampleGroup")}
                                </button>
                                {!sampleGroup.isFallback && (
                                  <button
                                    className="icon-action sample-delete-action sample-subproject-delete"
                                    type="button"
                                    onClick={() => onDeleteSampleGroup(sampleGroup)}
                                    disabled={Boolean(deletingSampleGroupId) || isAnalysing}
                                    aria-label={t("analysis.deleteSampleGroup")}
                                    title={t("analysis.deleteSampleGroup")}
                                  >
                                    <Icon name="trash" />
                                  </button>
                                )}
                              </div>
                            </div>
                          )}
                          <div className="sample-card-grid sample-project-samples">
                            {sampleGroup.samples.map((sample) => (
                              <div
                                className={[
                                  "sample-card analysis-sample-card",
                                  selected.includes(sample.id) ? "active" : "",
                                  draggingSampleId === sample.id ? "is-dragging" : "",
                                ].filter(Boolean).join(" ")}
                                key={`${group.id}-${sampleGroup.id}-${sample.id}`}
                                role="button"
                                tabIndex={isAnalysing ? -1 : 0}
                                draggable={!isAnalysing}
                                onDragStart={(e) => {
                                  e.dataTransfer.setData("sampleId", sample.id);
                                  e.dataTransfer.effectAllowed = "move";
                                  setDraggingSampleId(sample.id);
                                }}
                                onDragEnd={() => { setDraggingSampleId(""); setDragOverTargetId(""); }}
                                onClick={() => {
                                  if (!isAnalysing) {
                                    onToggleSample(sample.id);
                                  }
                                }}
                                onKeyDown={(event) => {
                                  if (isAnalysing) return;
                                  if (event.key === "Enter" || event.key === " ") {
                                    event.preventDefault();
                                    onToggleSample(sample.id);
                                  }
                                }}
                                aria-disabled={isAnalysing}
                              >
                                <label
                                  className="analysis-sample-select"
                                  aria-label={t("analysis.toggleSampleSelection")}
                                  onClick={(event) => event.stopPropagation()}
                                >
                                  <input
                                    type="checkbox"
                                    checked={selected.includes(sample.id)}
                                    disabled={isAnalysing}
                                    onChange={() => onToggleSample(sample.id)}
                                  />
                                </label>
                                <span className="sample-card-copy">
                                  <strong title={sample.display_name}>
                                    {truncateEnd(sample.display_name, UI_TEXT_LIMITS.cardTitle)}
                                  </strong>
                                  <small>
                                    {sample.document_titles?.length
                                      ? truncateMiddle(sample.document_titles.join(", "), UI_TEXT_LIMITS.table)
                                      : formatDateTime(sample.updated_at || sample.created_at, language)}
                                  </small>
                                  <GrainSizeHint status={grainSizeBySample[sample.id]} t={t} />
                                  {sample.merge_status === "pairing_conflict" && (
                                    <small className="pairing-hint" title={t("pairing.conflictHint")}>
                                      <Icon name="warning" />
                                      {t("pairing.sampleConflict")}
                                    </small>
                                  )}
                                </span>
                                <div className="sample-card-actions">
                                  <button
                                    className="icon-action sample-card-edit-action"
                                    type="button"
                                    onClick={(event) => {
                                      event.stopPropagation();
                                      onRenameSample({ id: sample.id, display_name: sample.display_name });
                                    }}
                                    disabled={isAnalysing}
                                    aria-label={t("analysis.renameSample")}
                                    title={t("analysis.renameSample")}
                                  >
                                    <Icon name="edit" />
                                  </button>
                                  <button
                                    className="icon-action sample-card-delete-action"
                                    type="button"
                                    onClick={(event) => {
                                      event.stopPropagation();
                                      handleDeleteSample(sample.id);
                                    }}
                                    disabled={deletingSampleId === sample.id || isAnalysing}
                                    aria-label={t("analysis.deleteSample")}
                                    title={t("analysis.deleteSample")}
                                  >
                                    <Icon name="trash" />
                                  </button>
                                </div>
                              </div>
                            ))}
                            {!sampleGroup.samples.length && (
                              <p className="muted sample-project-empty">{t("analysis.emptySampleGroup")}</p>
                            )}
                          </div>
                        </section>
                      );
                    })}
                    {!group.samples.length && (group.isFallback || !group.sampleGroups.some((sampleGroup) => !sampleGroup.isFallback)) && (
                      <p className="muted sample-project-empty">{t("analysis.emptyProjectFolder")}</p>
                    )}
                  </div>
                )}
              </section>
            );
          })}
          {!sampleProjectGroups.length && !isLoading && (
            <div className="recent-analysis-empty">
              <strong>{t("analysis.noProcessedSamples")}</strong>
              <p className="muted">{t("analysis.recentEmptyBody")}</p>
            </div>
          )}
          {isLoading && <p className="muted">{t("analysis.loadingSamples")}</p>}
        </div>
      </div>
      <RecentAnalysisPanel
        language={language}
        recentAnalyses={recentAnalyses}
        recentSamples={recentSamples}
        t={t}
        onOpen={onOpen}
      />
      {pairingProject && (
        <PairingPanel
          projectId={pairingProject.id}
          projectName={pairingProject.name}
          language={language}
          t={t}
          onClose={() => setPairingProject(null)}
          onChanged={onRefresh}
        />
      )}
    </div>
  );
}

function RecentAnalysisPanel({
  language,
  recentAnalyses,
  recentSamples,
  t,
  onOpen,
  onChooseSamples,
}) {
  const hasRecentAnalyses = recentAnalyses.length > 0;
  const hasRecentSamples = recentSamples.length > 0;

  return (
    <div className="recent-analysis-panel">
      <div className="recent-analysis-heading">
        <div>
          <span className="eyebrow">{t("analysis.recentEyebrow")}</span>
          <h2>{t("analysis.recentTitle")}</h2>
        </div>
        {onChooseSamples && (
          <button className="secondary-action inline" type="button" onClick={onChooseSamples}>
            {t("analysis.chooseSamples")}
          </button>
        )}
      </div>

      {hasRecentAnalyses && (
        <div className="recent-analysis-grid">
          {recentAnalyses.map((item) => (
            <button
              className="recent-analysis-card"
              key={item.id}
              type="button"
              onClick={() => onOpen(item.sample_ids || [], item.analysis_mode || "individual")}
            >
              <span>
                {item.analysis_mode === "average"
                  ? t("analysis.modeAverage")
                  : formatSampleCount(item.sample_count || item.sample_ids?.length || 0, language)}
              </span>
              <strong title={item.label}>
                {truncateEnd(item.label, UI_TEXT_LIMITS.cardTitle)}
              </strong>
              <small>
                {item.document_titles?.length
                  ? truncateMiddle(item.document_titles.join(", "), UI_TEXT_LIMITS.table)
                  : formatDateTime(item.updated_at, language)}
              </small>
            </button>
          ))}
        </div>
      )}

      {!hasRecentAnalyses && hasRecentSamples && (
        <div className="recent-analysis-grid">
          {recentSamples.map((sample) => (
            <button
              className="recent-analysis-card"
              key={sample.id}
              type="button"
              onClick={() => onOpen([sample.id])}
            >
              <span>{formatSourceReportCount(sample.document_count || 0, language)}</span>
              <strong title={sample.display_name}>
                {truncateEnd(sample.display_name, UI_TEXT_LIMITS.cardTitle)}
              </strong>
              <small>
                {sample.document_titles?.length
                  ? truncateMiddle(sample.document_titles.join(", "), UI_TEXT_LIMITS.table)
                  : formatDateTime(sample.updated_at || sample.created_at, language)}
              </small>
            </button>
          ))}
        </div>
      )}

      {!hasRecentAnalyses && !hasRecentSamples && (
        <div className="recent-analysis-empty">
          <strong>{t("analysis.noProcessedSamples")}</strong>
          <p className="muted">{t("analysis.recentEmptyBody")}</p>
        </div>
      )}
    </div>
  );
}

function formatPercent(value) {
  if (value == null || Number.isNaN(Number(value))) {
    return "-";
  }
  return `${Math.round(Number(value) * 100)}%`;
}

function normalizeParameterOrderKey(value) {
  return String(value || "")
    .toLowerCase()
    .replace(/[μµ]/g, "u")
    .replace(/\s+/g, " ")
    .trim();
}

const RAW_PARAMETER_ORDER_INDEX = new Map(
  RAW_PARAMETER_DISPLAY_ORDER.map((parameter, index) => [normalizeParameterOrderKey(parameter), index]),
);

function getRawParameterOrderIndex(parameter) {
  const key = normalizeParameterOrderKey(parameter);
  if (RAW_PARAMETER_ORDER_INDEX.has(key)) {
    return RAW_PARAMETER_ORDER_INDEX.get(key);
  }
  return Number.MAX_SAFE_INTEGER;
}

function sortByParameterOrder(rows) {
  return [...rows].sort(
    (a, b) =>
      getRawParameterOrderIndex(a.parameter) - getRawParameterOrderIndex(b.parameter) ||
      String(a.parameter || "").localeCompare(String(b.parameter || "")),
  );
}

function AnalyticsDashboard({
  analysis,
  targets,
  colors,
  selectedTarget,
  onTargetSelect,
  distanceData,
  distanceLoading,
  distanceError,
  parameterData,
  selectedParameter,
  onParameterSelect,
  parameterQuery,
  onParameterQuery,
  rawQuery,
  onRawQuery,
  language,
  t,
  onChooseSamples,
  onRenameSample,
  onCorrectionChange,
  normOverrides = [],
  onApplyNormOverrides,
  onUploadNormTemplate,
}) {
  const samples = analysis.samples || [];
  const [isNormEditorOpen, setIsNormEditorOpen] = useState(false);
  const normOverridesKey = JSON.stringify(overridesForApi(normOverrides));
  const parameterSamples = parameterData?.samples || [];
  const sampleKey = samples.map((sample) => sample.sample_id).join("|");
  const [activeDashboardTab, setActiveDashboardTab] = useState("overview");
  const [rawScoreSampleIds, setRawScoreSampleIds] = useState([]);
  const [reportTitle, setReportTitle] = useState("");
  const [isReportBuilderOpen, setIsReportBuilderOpen] = useState(false);
  const reportPreviewRef = useRef(null);
  const [reportSections, setReportSections] = useState({
    charts: true,
    distance: false,
    notes: true,
    methodology: true,
    // Detailed report only.
    criteria: true,
    measured: true,
    calculations: false,
  });
  const [reportDetail, setReportDetail] = useState("summary");
  // The uses the report details (criteria, distance to the norm); empty means
  // each sample's own best use.
  const [reportUses, setReportUses] = useState([]);
  const [reportDistances, setReportDistances] = useState({ key: "", items: [] });
  const [scoreDetail, setScoreDetail] = useState(null);

  useEffect(() => {
    setRawScoreSampleIds((current) => {
      const ids = samples.map((sample) => sample.sample_id);
      const kept = current.filter((id) => ids.includes(id));
      return kept.length ? kept : ids;
    });
  }, [sampleKey]);

  const targetSummaries = useMemo(() => {
    return targets
      .map((target) => {
        // value is null when the sample has no measured criterion for the
        // target: shown as "–", left out of the average and never "best".
        const values = samples.map((sample) => ({
          sample,
          value: hasNoMeasuredCriteria(sample.coverage?.[target]) ? null : Number(sample.scores?.[target] ?? 0),
          coverage: sample.coverage?.[target] ?? null,
        }));
        const avg = averageNumbers(values.map((item) => item.value));
        const best = values.reduce(
          (current, item) => (item.value != null && item.value > current.value ? item : current),
          { sample: null, value: -Infinity },
        );
        // A score is normalised only over the criteria a sample actually has a
        // value for, so a sample measuring one criterion out of sixteen can
        // score 1.00. Carry the average share of criteria behind the score so
        // the chart can say how much it rests on.
        const covered = values.filter((item) => item.coverage);
        const coverage = covered.length
          ? covered.reduce((sum, item) => sum + Number(item.coverage.fraction ?? 0), 0) /
            covered.length
          : null;
        const criteriaTotal = covered.length ? covered[0].coverage.criteria_total ?? null : null;
        return { name: target, avg, best, values, coverage, criteriaTotal };
      })
      .sort((a, b) => (b.avg ?? -1) - (a.avg ?? -1));
  }, [samples, targets]);

  const selectedRawScoreSamples = useMemo(() => {
    const active = new Set(rawScoreSampleIds);
    return samples.filter((sample) => active.has(sample.sample_id));
  }, [rawScoreSampleIds, samples]);

  const reportSamples = useMemo(
    () => (selectedRawScoreSamples.length ? selectedRawScoreSamples : samples),
    [samples, selectedRawScoreSamples],
  );

  // The individual samples behind the scores, each with its measured values.
  // In average mode that is the averaged sample's members.
  const detailSamples = useMemo(() => {
    const scoredBySample = new Map(
      parameterSamples.map((sample) => [sample.sample_id, sample.scored_parameters || []]),
    );
    return samples.flatMap(
      (sample) =>
        sample.members ?? [{ ...sample, scored_parameters: scoredBySample.get(sample.sample_id) || [] }],
    );
  }, [parameterSamples, samples]);
  const averageSample = samples.length === 1 && samples[0].members ? samples[0] : null;

  // Opened from a target (no sample given) it starts on the best-scoring sample.
  function openScoreDetail(target, sampleId = "") {
    const best = detailSamples.reduce(
      (current, sample) =>
        Number(sample.scores?.[target] ?? -1) > Number(current?.scores?.[target] ?? -1) ? sample : current,
      null,
    );
    setScoreDetail({ target, sampleId: sampleId || best?.sample_id || "" });
  }

  const allRawRows = useMemo(() => {
    return parameterSamples
      .flatMap((sample) =>
        (sample.raw_parameters || []).map((row) => ({
          ...row,
          display_name: sample.display_name,
        })),
      );
  }, [parameterSamples]);

  const rawRows = useMemo(() => {
    const query = rawQuery.trim().toLowerCase();
    const active = new Set(rawScoreSampleIds);
    return allRawRows
      .filter((row) => !active.size || active.has(row.sample_id))
      .filter((row) => {
        if (!query) {
          return true;
        }
        return [row.display_name, row.parameter, row.value, row.unit, row.document_title]
          .filter(Boolean)
          .join(" ")
          .toLowerCase()
          .includes(query);
      });
  }, [allRawRows, rawQuery, rawScoreSampleIds]);

  const matchedRows = useMemo(() => {
    const query = parameterQuery.trim().toLowerCase();
    const active = new Set(rawScoreSampleIds);
    return parameterSamples
      .flatMap((sample) =>
        (sample.scored_parameters || []).map((row) => ({
          ...row,
          display_name: sample.display_name,
        })),
      )
      .filter((row) => !active.size || active.has(row.sample_id))
      .filter((row) => {
        if (!query) {
          return true;
        }
        return [row.display_name, row.parameter, row.value, row.document_title]
          .filter(Boolean)
          .join(" ")
          .toLowerCase()
          .includes(query);
      })
      .sort((a, b) => {
        const orderDifference = getRawParameterOrderIndex(a.parameter) - getRawParameterOrderIndex(b.parameter);
        if (orderDifference !== 0) {
          return orderDifference;
        }
        const parameterDifference = String(a.parameter || "").localeCompare(String(b.parameter || ""));
        if (parameterDifference !== 0) {
          return parameterDifference;
        }
        return String(a.display_name || "").localeCompare(String(b.display_name || ""));
      });
  }, [parameterQuery, parameterSamples, rawScoreSampleIds]);

  const reportSectionOptions = [
    {
      key: "charts",
      label: t("report.includeCharts"),
      available: targetSummaries.length > 0 && reportSamples.length > 0,
    },
    {
      key: "distance",
      label: t("report.includeDistance"),
      available: targetSummaries.length > 0,
    },
    {
      key: "notes",
      label: t("report.includeNotes"),
      available: true,
    },
    {
      key: "methodology",
      label: t("report.includeMethodology"),
      available: true,
    },
  ];
  const reportDetailOptions = [
    { key: "criteria", label: t("report.includeCriteria"), available: true },
    { key: "measured", label: t("report.includeMeasured"), available: true },
    { key: "calculations", label: t("report.includeCalculations"), available: true },
  ];
  const showReportUsePicker =
    reportSections.distance || (reportDetail === "detailed" && reportSections.criteria);

  // Uses picked that are no longer in the analysis are dropped.
  const reportUsesKept = reportUses.filter((use) => targets.includes(use));
  // The distance section is averaged per use, so with "best use per sample"
  // it shows the use with the best average score.
  const reportDistanceTargets = reportUsesKept.length
    ? reportUsesKept
    : [targetSummaries.find((summary) => summary.avg != null)?.name].filter(Boolean);

  // The individual samples behind the report's selection; in average mode the
  // averaged sample's members.
  const reportDetailSamples = useMemo(() => {
    const ids = new Set(reportSamples.map((sample) => sample.sample_id));
    return averageSample ? detailSamples : detailSamples.filter((sample) => ids.has(sample.sample_id));
  }, [averageSample, detailSamples, reportSamples]);
  const reportDetailKey = reportDetailSamples.map((sample) => sample.sample_id).join("|");
  const reportDistanceKey = `${reportDetailKey}#${reportDistanceTargets.join("|")}#${normOverridesKey}`;

  // Distance-to-norm for the report's own sample selection and picked uses,
  // fetched only while the builder is open with that section switched on.
  useEffect(() => {
    if (!isReportBuilderOpen || !reportSections.distance || !reportDetailKey || !reportDistanceTargets.length) {
      return undefined;
    }
    let cancelled = false;
    const ids = reportDetailKey.split("|");
    Promise.all(
      reportDistanceTargets.map((target) =>
        runAnalysisDistance(ids, target)
          .then((data) => ({ target, data }))
          .catch(() => null),
      ),
    ).then((items) => {
      if (!cancelled) {
        setReportDistances({ key: reportDistanceKey, items: items.filter(Boolean) });
      }
    });
    return () => {
      cancelled = true;
    };
    // reportDistanceKey covers the samples and the targets.
  }, [isReportBuilderOpen, reportDistanceKey, reportSections.distance]);

  function toggleReportUse(use) {
    setReportUses((current) =>
      current.includes(use) ? current.filter((item) => item !== use) : [...current, use],
    );
  }

  const reportTitleText = reportTitle || t("report.defaultTitle");
  const reportHtml = useMemo(
    () =>
      buildReport({
        title: reportTitleText,
        detail: reportDetail,
        sections: reportSections,
        samples: reportSamples,
        detailSamples: reportDetailSamples,
        targets,
        targetSummaries,
        colors,
        rules: analysis.rules ?? null,
        uses: reportUsesKept,
        distances: reportDistances.key === reportDistanceKey ? reportDistances.items : [],
        normOverrides: normOverrides.filter((item) => !item.stale),
        sortRows: sortByParameterOrder,
        language,
        t,
      }),
    [
      analysis.rules,
      colors,
      language,
      reportDetail,
      reportDetailSamples,
      reportDistanceKey,
      reportDistances,
      normOverrides,
      reportSamples,
      reportSections,
      reportTitleText,
      reportUsesKept.join("|"),
      t,
      targetSummaries,
      targets,
    ],
  );

  const targetOptions = useMemo(
    () => targetSummaries.map((summary) => ({ value: summary.name, label: summary.name })),
    [targetSummaries],
  );

  function toggleRawScoreSample(sampleId) {
    setRawScoreSampleIds((current) => {
      if (current.includes(sampleId)) {
        return current.filter((id) => id !== sampleId);
      }
      return [...current, sampleId];
    });
  }

  function toggleReportSection(key) {
    setReportSections((current) => ({
      ...current,
      [key]: !current[key],
    }));
  }

  // The preview frame is the only renderer: saving a PDF goes through the
  // browser's print dialog, so the file is exactly what the preview shows.
  // Browsers name the saved PDF after the top-level document title, so it is
  // swapped for the report title while the dialog is open.
  function handlePrintReportPreview() {
    const previewWindow = reportPreviewRef.current?.contentWindow;
    if (!previewWindow) {
      return;
    }
    const appTitle = document.title;
    const restoreTitle = () => {
      document.title = appTitle;
    };
    document.title = reportTitleText;
    previewWindow.addEventListener("afterprint", restoreTitle, { once: true });
    logClientActivity("report", { sampleCount: reportSamples.length });
    const fontsReady = previewWindow.document.fonts?.ready ?? Promise.resolve();
    fontsReady.then(() => {
      previewWindow.focus();
      previewWindow.print();
    });
  }

  return (
    <div className="analytics-stage">
      <div className="analysis-tabbar">
        <div className="analysis-tab-buttons">
          <button
            className={activeDashboardTab === "overview" ? "active" : ""}
            type="button"
            onClick={() => setActiveDashboardTab("overview")}
          >
            {t("analysis.overviewTab")}
          </button>
          <button
            className={activeDashboardTab === "rawScore" ? "active" : ""}
            type="button"
            onClick={() => setActiveDashboardTab("rawScore")}
          >
            {t("analysis.rawScoreTab")}
          </button>
        </div>
        <div className="analysis-tab-actions">
          <button
            className="primary-action inline report-open-action"
            type="button"
            onClick={() => setIsReportBuilderOpen(true)}
          >
            {t("common.report")}
          </button>
          {onApplyNormOverrides ? (
            <button
              className="secondary-action inline analysis-tab-action"
              type="button"
              onClick={() => setIsNormEditorOpen(true)}
            >
              {t("norms.open")}
            </button>
          ) : null}
          <button className="secondary-action inline analysis-tab-action" type="button" onClick={onChooseSamples}>
            {t("analysis.chooseSamples")}
          </button>
        </div>
      </div>
      {normOverrides.length ? (
        <div className="norm-override-banner" role="status">
          <div>
            <strong>{t("norms.bannerTitle", { count: normOverrides.length })}</strong>
            <ul>
              {normOverrides.map((item) => (
                <li key={`${item.target}|${item.parameter}`}>{describeOverride(item, language, t)}</li>
              ))}
            </ul>
          </div>
          <div className="norm-override-banner-actions">
            <button className="secondary-action inline" type="button" onClick={() => setIsNormEditorOpen(true)}>
              {t("norms.edit")}
            </button>
            <button
              className="secondary-action inline"
              type="button"
              onClick={() => onApplyNormOverrides([]).catch(() => setIsNormEditorOpen(true))}
            >
              {t("norms.resetAll")}
            </button>
          </div>
        </div>
      ) : null}
      {isNormEditorOpen ? (
        <NormEditor
          samples={samples}
          targets={targets}
          initialTarget={selectedTarget}
          overrides={normOverrides}
          language={language}
          t={t}
          onApply={onApplyNormOverrides}
          onUploadTemplate={onUploadNormTemplate}
          onClose={() => setIsNormEditorOpen(false)}
        />
      ) : null}
      <div className="dashboard-grid">
        <section className={activeDashboardTab === "overview" ? "insight-card use-possibilities-card full" : "is-hidden"}>
          <UsePossibilitiesTable
            summaries={targetSummaries}
            onOpenDetail={(target) => openScoreDetail(target)}
            language={language}
            t={t}
          />
        </section>


        <section className={activeDashboardTab === "overview" ? "insight-card suitability-profile-card full" : "is-hidden"}>
          <div className="chart-header">
            <div>
              <span className="eyebrow">{t("dashboard.suitabilityCarousel")}</span>
              <h3>{t("dashboard.suitabilityProfile")}</h3>
            </div>
          </div>
          <div className="chart-wrapper chart-wrapper-large radar-chart-wrapper">
            <SuitabilityRadarChart
              targets={targets}
              samples={samples}
              colors={colors}
              selectedTarget={selectedTarget}
              onTargetSelect={onTargetSelect}
              language={language}
              t={t}
            />
          </div>
        </section>

        <section className={activeDashboardTab === "overview" ? "insight-card sample-ranking-card full" : "is-hidden"}>
          <div className="chart-header">
            <div>
              <span className="eyebrow">{t("dashboard.sampleRankingEyebrow")}</span>
              <h3>{t("dashboard.sampleRanking")}</h3>
              <p className="muted">{t("dashboard.sampleRankingHelp")}</p>
            </div>
          </div>
          <SampleRankingTable
            samples={samples}
            targetOptions={targetOptions}
            selectedTarget={selectedTarget}
            onTargetSelect={onTargetSelect}
            onOpenDetail={(sampleId) => openScoreDetail(selectedTarget, averageSample ? "" : sampleId)}
            language={language}
            t={t}
          />
        </section>

        <section className={activeDashboardTab === "rawScore" ? "insight-card raw-score-sample-card full" : "is-hidden"}>
          <div className="chart-header raw-score-toolbar">
            <div>
              <span className="eyebrow">{t("report.sampleSelection")}</span>
              <h3>{t("analysis.rawScoreTab")}</h3>
              <p className="muted">{t("report.sampleSelectionHelp")}</p>
            </div>
            <div className="raw-score-toolbar-actions">
              <span>{t("analysis.selectedCount", { count: rawScoreSampleIds.length || samples.length })}</span>
            </div>
          </div>
          <div className="raw-score-sample-list">
            {samples.map((sample) => (
              <span
                className={rawScoreSampleIds.includes(sample.sample_id) ? "raw-score-sample active" : "raw-score-sample"}
                key={sample.sample_id}
              >
                <label>
                  <input
                    checked={rawScoreSampleIds.includes(sample.sample_id)}
                    type="checkbox"
                    onChange={() => toggleRawScoreSample(sample.sample_id)}
                  />
                  <span title={sample.display_name}>
                    {truncateMiddle(sample.display_name, UI_TEXT_LIMITS.chip)}
                  </span>
                </label>
                <button
                  className="raw-score-sample-edit"
                  type="button"
                  onClick={() => onRenameSample(sample)}
                  aria-label={t("analysis.renameSample")}
                  title={t("analysis.renameSample")}
                >
                  <Icon name="edit" />
                </button>
              </span>
            ))}
          </div>
        </section>

        <section className={activeDashboardTab === "rawScore" ? "insight-card parameter-matrix-card full" : "is-hidden"}>
          <div className="chart-header">
            <div>
              <span className="eyebrow">{t("dashboard.parameterCockpit")}</span>
              <h3>{t("dashboard.matchedParameters")}</h3>
              <p className="muted">{t("dashboard.parameterCockpitBody")}</p>
            </div>
            <input
              className="dashboard-search"
              value={parameterQuery}
              onChange={(event) => onParameterQuery(event.target.value)}
              placeholder={t("dashboard.searchParameter")}
            />
          </div>
          <div className="table-scroll parameter-scroll">
            <table className="data-table parameter-table">
              <thead>
                <tr>
                  <th>{t("common.sample")}</th>
                  <th>{t("dashboard.rawParameter")}</th>
                  <th>{t("common.value")}</th>
                  <th>{t("common.unit")}</th>
                  <th>{t("common.report")}</th>
                </tr>
              </thead>
              <tbody>
                {matchedRows.slice(0, 240).map((row, index) => (
                  <tr key={`${row.sample_id}-${row.document_id}-${row.parameter}-${row.value}-${index}`}>
                    <td title={row.display_name}>
                      {truncateMiddle(row.display_name, UI_TEXT_LIMITS.table)}
                    </td>
                    <td>{formatParameterName(row.parameter)}</td>
                    <td className="number value-cell">
                      {formatValue(row.value, language)}
                      {row.correction ? (
                        <span
                          className="correction-badge"
                          title={[
                            row.correction.original_value == null
                              ? t("correction.noOriginal")
                              : t("correction.original", {
                                  value: formatValue(row.correction.original_value, language),
                                  unit: row.unit || "",
                                }),
                            row.correction.note,
                          ].filter(Boolean).join(" · ")}
                        >
                          {t("correction.badge")}
                        </span>
                      ) : null}
                    </td>
                    <td>{row.unit || "-"}</td>
                    <td title={row.document_title || row.document_id}>
                      {truncateMiddle(row.document_title || row.document_id, UI_TEXT_LIMITS.table)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>

        <section className={activeDashboardTab === "overview" ? "insight-card distance-panel full" : "is-hidden"}>
          <div className="chart-header">
            <div>
              <h3>{t("dashboard.distanceTitle")}</h3>
              <p className="muted">{t("dashboard.sampleCountHint")}</p>
            </div>
            <FilterSelect
              className="chart-target-select"
              label={t("dashboard.chooseGoal")}
              value={selectedTarget}
              onChange={onTargetSelect}
              options={targetOptions}
              disabled={!targetOptions.length}
            />
          </div>
          <div className="distance-wrapper distance-analysis-wrapper">
            {distanceLoading && <p className="muted">{t("dashboard.loadingDistances")}</p>}
            {distanceError && <p className="error-text">{distanceError}</p>}
            {!distanceLoading && !distanceError && (!distanceData || !distanceData.order.length) && (
              <p className="muted">{t("dashboard.noDistanceData", { target: selectedTarget })}</p>
            )}
            {!distanceLoading && !distanceError && distanceData && distanceData.order.length > 0 && (
              <DistanceChart distanceData={distanceData} language={language} t={t} />
            )}
          </div>
        </section>
      </div>

      {scoreDetail && (
        <ScoreDetailPanel
          target={scoreDetail.target}
          targets={targetSummaries.map((summary) => summary.name)}
          candidates={detailSamples}
          initialSampleId={scoreDetail.sampleId}
          averageSample={averageSample}
          sortRows={sortByParameterOrder}
          onTargetChange={(target) => setScoreDetail((current) => ({ ...current, target }))}
          onClose={() => setScoreDetail(null)}
          onCorrectionChange={onCorrectionChange}
          language={language}
          t={t}
        />
      )}

      {/* Portalled to <body> so the page header cannot paint over it. */}
      {isReportBuilderOpen && createPortal(
        <div className="modal-backdrop admin-company-backdrop report-builder-backdrop">
          <section
            aria-label={t("report.title")}
            aria-modal="true"
            className="modal-card report-builder-modal"
            role="dialog"
          >
            <div className="modal-header report-builder-header">
              <div>
                <span className="eyebrow">{t("report.eyebrow")}</span>
                <h3>{t("report.title")}</h3>
              </div>
              <button className="ghost-action" type="button" onClick={() => setIsReportBuilderOpen(false)}>
                {t("common.close")}
              </button>
            </div>

            <div className="report-builder-layout">
              <aside className="report-builder-controls">
                <label className="field-label">
                  {t("report.reportTitle")}
                  <input
                    value={reportTitle}
                    onChange={(event) => setReportTitle(event.target.value)}
                    placeholder={t("report.defaultTitle")}
                  />
                </label>

                <div className="report-builder-summary">
                  <span className="eyebrow">{t("report.sampleSelection")}</span>
                  <strong>{t("analysis.selectedCount", { count: reportSamples.length })}</strong>
                  <p className="muted">{t("report.sampleSelectionHelp")}</p>
                </div>

                <div className="report-detail-level" role="radiogroup" aria-label={t("report.detailLevel")}>
                  <span className="eyebrow">{t("report.detailLevel")}</span>
                  <div className="segmented-control">
                    {["summary", "detailed"].map((level) => (
                      <button
                        aria-checked={reportDetail === level}
                        className={reportDetail === level ? "active" : ""}
                        key={level}
                        role="radio"
                        type="button"
                        onClick={() => setReportDetail(level)}
                      >
                        {t(`report.detail.${level}`)}
                      </button>
                    ))}
                  </div>
                  <p className="muted">{t(`report.detail.${reportDetail}Help`)}</p>
                </div>

                {[
                  { title: t("report.availableSections"), options: reportSectionOptions, show: true },
                  { title: t("report.detailSections"), options: reportDetailOptions, show: reportDetail === "detailed" },
                ]
                  .filter((group) => group.show)
                  .map((group) => (
                    <div className="report-section-list report-builder-sections" key={group.title}>
                      <span className="report-group-title">{group.title}</span>
                      {group.options.map((option) => (
                        <label
                          className={option.available ? "report-check" : "report-check disabled"}
                          key={option.key}
                        >
                          <input
                            checked={Boolean(reportSections[option.key] && option.available)}
                            disabled={!option.available}
                            type="checkbox"
                            onChange={() => toggleReportSection(option.key)}
                          />
                          <span>{option.label}</span>
                        </label>
                      ))}
                    </div>
                  ))}

                {showReportUsePicker && targets.length ? (
                  <div className="report-section-list report-builder-sections report-use-picker">
                    <span className="report-group-title">{t("report.targets")}</span>
                    <label className="report-check">
                      <input
                        checked={!reportUsesKept.length}
                        type="checkbox"
                        onChange={() => setReportUses([])}
                      />
                      <span>{t("report.targets.best")}</span>
                    </label>
                    <div className="report-use-list">
                      {targetSummaries.map((summary) => (
                        <label className="report-check" key={summary.name}>
                          <input
                            checked={reportUsesKept.includes(summary.name)}
                            type="checkbox"
                            onChange={() => toggleReportUse(summary.name)}
                          />
                          <span>{summary.name}</span>
                        </label>
                      ))}
                    </div>
                  </div>
                ) : null}

                <p className="muted">{t("report.livePreviewHint")}</p>
                <p className="muted">{t("report.printHint")}</p>
              </aside>

              <section className="report-preview-pane">
                <div className="report-preview-toolbar">
                  <div>
                    <span className="eyebrow">{t("report.preview")}</span>
                    <strong>{reportTitleText}</strong>
                  </div>
                  <div className="report-preview-actions">
                    <button className="primary-action inline" type="button" onClick={handlePrintReportPreview}>
                      {t("report.savePdf")}
                    </button>
                  </div>
                </div>
                <iframe
                  className="report-preview-frame"
                  ref={reportPreviewRef}
                  srcDoc={reportHtml}
                  title={t("report.preview")}
                />
              </section>
            </div>
          </section>
        </div>,
        document.body,
      )}
    </div>
  );
}

function formatDistanceBarLabel(item, language) {
  const value = Math.abs(Number(item?.distance_pct) || 0).toLocaleString(getLocale(language), {
    maximumFractionDigits: 1,
  });
  const count = Number(item?.count);
  return Number.isFinite(count) && count > 0 ? `${value}% (n=${count})` : `${value}%`;
}

function alphaColor(hex, alpha = 0.2) {
  const fallback = readThemeColor("--accent", "#236b38");
  if (!hex) {
    return alphaColor(fallback, alpha);
  }
  const trimmed = hex.replace("#", "");
  if (trimmed.length !== 6) {
    return alphaColor(fallback, alpha);
  }
  const r = parseInt(trimmed.slice(0, 2), 16);
  const g = parseInt(trimmed.slice(2, 4), 16);
  const b = parseInt(trimmed.slice(4, 6), 16);
  return `rgba(${r}, ${g}, ${b}, ${alpha})`;
}

function UsePossibilitiesTable({
  summaries,
  onOpenDetail,
  language = DEFAULT_LANGUAGE,
  t = createTranslator(DEFAULT_LANGUAGE),
}) {
  if (!summaries.length) {
    return <p className="muted">{t("dashboard.noChartScores")}</p>;
  }

  return (
    <div className="possibilities-table-shell">
      <h3>{t("dashboard.usePossibilities")}</h3>
      <div className="possibilities-chart" role="list" aria-label={t("dashboard.usePossibilities")}>
        {summaries.map((summary) => {
          // avg is null when no sample has a measured criterion for the use.
          const noData = summary.avg == null;
          const value = Math.max(0, Math.min(Number(summary.avg) || 0, 1));
          // The track used to represent 0.9, not 1.0 (value * 111.111, clamped),
          // so every score from 0.90 to 1.00 drew an identical full-width bar and
          // ran past the last axis tick. Scores are a 0-1 domain; plot them as one.
          const scaledWidth = value * 100;
          const labelInside = scaledWidth >= 94;
          const score = noData
            ? "–"
            : value.toLocaleString(getLocale(language), {
                style: "percent",
                maximumFractionDigits: 0,
              });
          // One sample: how many of the use's criteria it has a value for.
          // Several: just the use's criteria count; the ranking table and the
          // score breakdown say per sample what is missing.
          const coverageLabel =
            summary.values.length === 1
              ? formatCoverageCount(summary.values[0].coverage, t) || null
              : summary.criteriaTotal
                ? t("dashboard.criteriaTotal", { total: summary.criteriaTotal })
                : null;
          return (
            <div
              className="possibilities-chart-row"
              key={summary.name}
              role="listitem"
              aria-label={
                coverageLabel
                  ? `${summary.name}: ${score} (${coverageLabel})`
                  : `${summary.name}: ${score}`
              }
              style={{
                "--bar-width": `${scaledWidth}%`,
                "--score-label-left": labelInside
                  ? `calc(${scaledWidth}% - 2.25rem)`
                  : `min(calc(${scaledWidth}% + 0.45rem), calc(100% - 2.65rem))`,
                "--score-label-color": labelInside ? "#fffdf7" : "var(--text)",
              }}
            >
              <span className="possibilities-chart-label" title={summary.name}>
                <span className="possibilities-chart-name">
                  <span className="possibilities-chart-target">{summary.name}</span>
                  {coverageLabel ? (
                    <em className="possibilities-coverage" title={t("dashboard.coverageHelp")}>
                      {coverageLabel}
                    </em>
                  ) : null}
                </span>
                {onOpenDetail ? (
                  <button
                    aria-label={t("transparency.openDetails", { target: summary.name })}
                    className="score-detail-trigger"
                    title={t("transparency.openDetails", { target: summary.name })}
                    type="button"
                    onClick={() => onOpenDetail(summary.name)}
                  >
                    <Icon name="info" />
                  </button>
                ) : null}
              </span>
              <span
                className={onOpenDetail ? "possibilities-chart-track is-clickable" : "possibilities-chart-track"}
                aria-hidden="true"
                onClick={onOpenDetail ? () => onOpenDetail(summary.name) : undefined}
              >
                <i />
                <strong>{score}</strong>
              </span>
            </div>
          );
        })}
        <div className="possibilities-axis" aria-hidden="true">
          {[0, 0.2, 0.4, 0.6, 0.8, 1].map((tick) => (
            <span key={tick} style={{ "--tick": tick }}>
              {tick.toLocaleString(getLocale(language), {
                style: "percent",
                maximumFractionDigits: 0,
              })}
            </span>
          ))}
        </div>
        <p className="possibilities-axis-label">{t("dashboard.averageScore")}</p>
      </div>
    </div>
  );
}

function SampleRankingTable({
  samples,
  targetOptions,
  selectedTarget,
  onTargetSelect,
  onOpenDetail,
  language = DEFAULT_LANGUAGE,
  t = createTranslator(DEFAULT_LANGUAGE),
}) {
  const [includeIncompleteGrain, setIncludeIncompleteGrain] = useState(false);
  const grainFilter = useMemo(() => rankingGrainFilter(samples), [samples]);
  const shownSamples =
    grainFilter.applies && !includeIncompleteGrain ? grainFilter.complete : samples;

  const ranked = useMemo(() => {
    // A sample with no measured criterion for the target has no score ("–")
    // and is listed last.
    return shownSamples
      .map((sample) => {
        const score = measuredScore(sample, selectedTarget);
        return { sample, value: score == null ? null : Math.max(0, Math.min(score, 1)) };
      })
      .sort((a, b) => (b.value ?? -1) - (a.value ?? -1));
  }, [shownSamples, selectedTarget]);

  return (
    <div className="sample-ranking-shell">
      <FilterSelect
        className="chart-target-select"
        label={t("dashboard.chooseGoal")}
        value={selectedTarget}
        onChange={onTargetSelect}
        options={targetOptions}
        disabled={!targetOptions.length}
      />
      {!targetOptions.length ? (
        <p className="muted">{t("dashboard.noChartScores")}</p>
      ) : (
        <div className="table-scroll">
          <table className="data-table sample-ranking-table">
            <thead>
              <tr>
                <th>{t("dashboard.rankColumn")}</th>
                <th>{t("common.sample")}</th>
                <th>{t("dashboard.activeScore")}</th>
                <th>{t("transparency.col.criteria")}</th>
                {onOpenDetail ? <th aria-label={t("transparency.eyebrow")} /> : null}
              </tr>
            </thead>
            <tbody>
              {ranked.map((row, index) => {
                const coverage = row.sample.coverage?.[selectedTarget] ?? null;
                const lowCoverage = isLowCoverage(coverage);
                return (
                  <tr key={row.sample.sample_id} className={index === 0 && row.value != null ? "is-active" : ""}>
                    <td>{row.value == null ? "–" : index + 1}</td>
                    <td title={row.sample.display_name}>
                      {truncateMiddle(row.sample.display_name, UI_TEXT_LIMITS.table)}
                    </td>
                    <td className="number" title={row.value == null ? t("transparency.noDataLong") : undefined}>
                      {row.value == null
                        ? "–"
                        : row.value.toLocaleString(getLocale(language), {
                            style: "percent",
                            minimumFractionDigits: 0,
                            maximumFractionDigits: 0,
                          })}
                    </td>
                    <td className="coverage-cell">
                      <span>{formatCoverageCount(coverage, t) || "-"}</span>
                      {lowCoverage && row.value != null ? <IncompleteTag coverage={coverage} t={t} /> : null}
                    </td>
                    {onOpenDetail ? (
                      <td className="score-detail-cell">
                        <button
                          aria-label={t("transparency.openDetails", { target: selectedTarget })}
                          className="score-detail-trigger"
                          title={t("transparency.openDetails", { target: selectedTarget })}
                          type="button"
                          onClick={() => onOpenDetail(row.sample.sample_id)}
                        >
                          <Icon name="info" />
                        </button>
                      </td>
                    ) : null}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
      {grainFilter.applies ? (
        <label className="ranking-filter-toggle" title={t("dashboard.rankingIncludeIncompleteGrainLong")}>
          <input
            checked={includeIncompleteGrain}
            type="checkbox"
            onChange={(event) => setIncludeIncompleteGrain(event.target.checked)}
          />
          {t("dashboard.rankingIncludeIncompleteGrain", { count: grainFilter.incompleteCount })}
        </label>
      ) : null}
    </div>
  );
}

function SuitabilityBarChart({ targets, samples, colors, selectedTarget, onTargetSelect, t }) {
  const chartRef = useRef(null);
  const selectedIndex = targets.indexOf(selectedTarget);
  const chartColors = getChartPalette();
  const textColor = readThemeColor("--text", "#12351f");
  const gridColor = alphaColor(readThemeColor("--accent-dark", "#174d2a"), 0.12);

  if (!targets.length || !samples.length) {
    return <p className="muted">{t("dashboard.noChartScores")}</p>;
  }

  const datasets = samples.map((sample, index) => {
    const color = colors[sample.sample_id] || chartColors[index % chartColors.length];
    return {
      label: truncateMiddle(sample.display_name, UI_TEXT_LIMITS.chartLabel),
      data: targets.map((target) => sample.scores?.[target] ?? 0),
      backgroundColor: (context) => {
        if (selectedIndex === -1) {
          return alphaColor(color, 0.65);
        }
        return context.dataIndex === selectedIndex
          ? alphaColor(color, 0.85)
          : alphaColor(color, 0.3);
      },
      borderColor: (context) => {
        if (selectedIndex === -1) {
          return color;
        }
        return context.dataIndex === selectedIndex ? color : alphaColor(color, 0.4);
      },
      borderWidth: 1.5,
      borderRadius: 8,
      barThickness: 14,
    };
  });

  const data = {
    labels: targets,
    datasets,
  };

  function handleClick(event) {
    if (!onTargetSelect || !chartRef.current) {
      return;
    }
    const elements = getElementAtEvent(chartRef.current, event);
    if (!elements.length) {
      return;
    }
    const { index } = elements[0];
    const label = data.labels[index];
    if (label) {
      onTargetSelect(label);
    }
  }

  const options = {
    indexAxis: "y",
    responsive: true,
    maintainAspectRatio: false,
    interaction: {
      mode: "nearest",
      intersect: true,
    },
    scales: {
      x: {
        min: 0,
        max: 1,
        ticks: {
          callback: (value) => `${Math.round(value * 100)}%`,
        },
        grid: {
          color: gridColor,
        },
      },
      y: {
        ticks: {
          color: textColor,
          font: { size: 11 },
        },
      },
    },
    plugins: {
      legend: {
        display: samples.length > 1,
        position: "bottom",
      },
      tooltip: {
        enabled: false,
      },
    },
  };

  return <Bar ref={chartRef} data={data} options={options} onClick={handleClick} />;
}

function createRadarZonePlugin(zoneCount, language = DEFAULT_LANGUAGE) {
  if (zoneCount < 2) {
    return null;
  }

  return {
    id: `radar-zone-background-${zoneCount}`,
    beforeDraw(chart) {
      const scale = chart.scales?.r;
      if (!scale || !Number.isFinite(scale.xCenter) || !Number.isFinite(scale.yCenter) || !scale.drawingArea) {
        return;
      }

      const { ctx } = chart;
      const centerX = scale.xCenter;
      const centerY = scale.yCenter;
      const radius = scale.drawingArea;
      const slice = (Math.PI * 2) / zoneCount;

      ctx.save();
      RADAR_APPLICATION_ZONES.forEach((zone) => {
        if (zone.start >= zoneCount) {
          return;
        }

        const boundedEnd = Math.min(zone.end, zoneCount - 1);
        const startAngle = -Math.PI / 2 + zone.start * slice - slice / 2;
        const endAngle = -Math.PI / 2 + boundedEnd * slice + slice / 2;

        ctx.beginPath();
        ctx.moveTo(centerX, centerY);
        ctx.arc(centerX, centerY, radius, startAngle, endAngle);
        ctx.closePath();
        ctx.fillStyle = zone.color;
        ctx.fill();
      });

      ctx.beginPath();
      ctx.arc(centerX, centerY, radius, 0, Math.PI * 2);
      ctx.strokeStyle = "rgba(18, 53, 31, 0.08)";
      ctx.lineWidth = 1;
      ctx.stroke();
      ctx.restore();
    },
    afterDatasetsDraw(chart) {
      const scale = chart.scales?.r;
      if (!scale || !Number.isFinite(scale.xCenter) || !Number.isFinite(scale.yCenter) || !scale.drawingArea) {
        return;
      }

      const { ctx } = chart;
      ctx.save();
      ctx.fillStyle = readThemeColor("--muted", "#6f7b6c");
      ctx.font = "700 12px Inter, Arial, sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "middle";
      RADAR_GRID_LEVELS.forEach((level) => {
        const distance = scale.drawingArea * level;
        const tickLabel = level.toLocaleString(getLocale(language), {
          style: "percent",
          maximumFractionDigits: 0,
        });
        ctx.fillText(tickLabel, scale.xCenter + 16, scale.yCenter - distance);
      });
      ctx.restore();
    },
  };
}

function SuitabilityRadarChart({ targets, samples, colors, selectedTarget, onTargetSelect, language = DEFAULT_LANGUAGE, t }) {
  const chartRef = useRef(null);
  const selectedIndex = targets.indexOf(selectedTarget);
  const chartColors = getChartPalette();
  const textColor = readThemeColor("--text", "#12351f");
  const gridColor = alphaColor(readThemeColor("--accent-dark", "#174d2a"), 0.14);
  const sampleIdKey = samples.map((sample) => sample.sample_id).join("|");
  const radarZonePlugin = useMemo(
    () => createRadarZonePlugin(targets.length, language),
    [targets.length, language],
  );
  // Start with one sample: overlaid polygons become unreadable past two or
  // three, so further samples are added explicitly with the toggles below.
  const [visibleSampleIds, setVisibleSampleIds] = useState(() => samples.slice(0, 1).map((sample) => sample.sample_id));

  useEffect(() => {
    const nextIds = samples.map((sample) => sample.sample_id);
    setVisibleSampleIds((currentIds) => {
      const validCurrentIds = currentIds.filter((sampleId) => nextIds.includes(sampleId));
      return validCurrentIds.length ? validCurrentIds : nextIds.slice(0, 1);
    });
  }, [sampleIdKey]);

  if (!targets.length || !samples.length) {
    return <p className="muted">{t("dashboard.noChartScores")}</p>;
  }

  const visibleSampleIdSet = new Set(visibleSampleIds);
  const visibleSamples = samples.filter((sample) => visibleSampleIdSet.has(sample.sample_id));
  const datasets = visibleSamples.map((sample) => {
    const sampleIndex = Math.max(0, samples.findIndex((item) => item.sample_id === sample.sample_id));
    const color = colors[sample.sample_id] || chartColors[sampleIndex % chartColors.length];
    return {
      label: truncateMiddle(sample.display_name, UI_TEXT_LIMITS.chartLabel),
      data: targets.map((target) => sample.scores?.[target] ?? 0),
      borderColor: color,
      backgroundColor: alphaColor(color, visibleSamples.length > 1 ? 0.15 : 0.25),
      pointBackgroundColor: (context) => {
        if (selectedIndex === -1) {
          return color;
        }
        return context.dataIndex === selectedIndex ? color : alphaColor(color, 0.45);
      },
      // An axis with no measured criterion sits at the centre like a 0; it
      // gets no dot, as in the report.
      pointRadius: (context) => {
        if (hasNoMeasuredCriteria(sample.coverage?.[targets[context.dataIndex]])) {
          return 0;
        }
        if (selectedIndex === -1) {
          return 3;
        }
        return context.dataIndex === selectedIndex ? 5 : 2;
      },
      borderWidth: 2.5,
    };
  });

  function toggleSampleVisibility(sampleId) {
    setVisibleSampleIds((currentIds) => {
      if (!currentIds.includes(sampleId)) {
        return [...currentIds, sampleId];
      }
      // Keep the last sample on screen rather than drawing an empty chart.
      return currentIds.length > 1
        ? currentIds.filter((visibleSampleId) => visibleSampleId !== sampleId)
        : currentIds;
    });
  }

  const data = {
    labels: targets,
    datasets,
  };

  function handleClick(event) {
    if (!onTargetSelect || !chartRef.current) {
      return;
    }
    const elements = getElementAtEvent(chartRef.current, event);
    if (!elements.length) {
      return;
    }
    const { index } = elements[0];
    const label = data.labels[index];
    if (label) {
      onTargetSelect(label);
    }
  }

  const options = {
    responsive: true,
    maintainAspectRatio: false,
    interaction: {
      mode: "nearest",
      intersect: true,
    },
    scales: {
      r: {
        min: 0,
        max: 1,
        ticks: {
          display: false,
          stepSize: 0.2,
          backdropColor: "transparent",
        },
        grid: {
          color: gridColor,
          circular: true,
        },
        angleLines: {
          color: alphaColor(readThemeColor("--accent-dark", "#174d2a"), 0.12),
        },
        pointLabels: {
          color: textColor,
          font: { family: '"Inter Tight", "Inter", "Segoe UI", sans-serif', size: 11, weight: 800 },
        },
      },
    },
    plugins: {
      legend: {
        display: false,
      },
      tooltip: {
        enabled: false,
      },
    },
  };

  return (
    <div className="radar-chart-panel">
      <div className="radar-chart-canvas">
        <Radar
          ref={chartRef}
          data={data}
          options={options}
          plugins={radarZonePlugin ? [radarZonePlugin] : []}
          onClick={handleClick}
        />
      </div>
      <div className="radar-zone-legend" aria-label={t("dashboard.radarZones")}>
        {RADAR_APPLICATION_ZONES.map((zone) => (
          <span key={zone.key}>
            <i style={{ backgroundColor: zone.legendColor, borderColor: zone.legendColor }} />
            {t(`dashboard.radarZone.${zone.key}`)}
          </span>
        ))}
      </div>
      {samples.length > 1 && (
        <div className="radar-sample-toggles" aria-label={t("report.sampleSelection")}>
          {samples.map((sample, index) => {
            const color = colors[sample.sample_id] || chartColors[index % chartColors.length];
            const isVisible = visibleSampleIdSet.has(sample.sample_id);
            return (
              <label className={isVisible ? "radar-sample-toggle active" : "radar-sample-toggle"} key={sample.sample_id}>
                <input
                  checked={isVisible}
                  type="checkbox"
                  onChange={() => toggleSampleVisibility(sample.sample_id)}
                />
                <i aria-hidden="true" style={{ "--sample-color": color, backgroundColor: alphaColor(color, 0.14) }} />
                <span title={sample.display_name}>
                  {truncateMiddle(sample.display_name, UI_TEXT_LIMITS.chip)}
                </span>
              </label>
            );
          })}
        </div>
      )}
    </div>
  );
}

function DistanceChart({ distanceData, language = DEFAULT_LANGUAGE, t }) {
  const featureOrder = distanceData.order || [];
  const byFeature = new Map();
  distanceData.features.forEach((item) => {
    const list = byFeature.get(item.feature) || [];
    list.push(item);
    byFeature.set(item.feature, list);
  });
  const maxAbs = Math.max(
    1,
    ...distanceData.features.map((item) => Math.abs(Number(item.distance_pct) || 0)),
  );
  const axisLimit = Math.ceil(maxAbs / 25) * 25;
  const axisTicks = [-axisLimit, -axisLimit / 2, 0, axisLimit / 2, axisLimit];
  const formatAxisTick = (value) =>
    `${value > 0 ? "+" : ""}${value.toLocaleString(getLocale(language), {
      maximumFractionDigits: 1,
    })}%`;

  return (
    <div className="distance-analysis-chart">
      <div className="distance-legend" aria-hidden="true">
        <span>
          <i className="passing" />
          {t("dashboard.distancePassing")}
        </span>
        <span>
          <i className="failing" />
          {t("dashboard.distanceFailing")}
        </span>
      </div>
      <div className="distance-chart-rows">
        {featureOrder.map((feature) => {
          const rows = byFeature.get(feature) || [];
          const rowItems = rows.map((item, index) => {
            const value = Number(item.distance_pct) || 0;
            const label = formatDistanceBarLabel(item, language);
            const barCount = Math.max(rows.length, 1);
            const trackHeight = Math.max(78, barCount * 30 + 18);
            const top = (trackHeight - barCount * 30) / 2 + index * 30 + 3;
            const width = Math.min(42, (Math.abs(value) / axisLimit) * 42);
            const startsRight = value >= 0;
            const statusClass = item.status === "Passing" ? "passing" : "failing";
            return {
              index,
              label,
              startsRight,
              statusClass,
              top,
              width,
              key: `${feature}-${item.status}-${item.direction || "same"}`,
            };
          });
          return (
            <div className="distance-row" key={feature}>
              <span className="distance-feature" title={formatParameterName(feature)}>
                {formatParameterName(feature)}
              </span>
              <div
                className="distance-track"
                style={{ "--bar-count": Math.max(rows.length, 1) }}
                aria-label={`${feature} distances`}
              >
                <span className="distance-zero" />
                {rowItems.map((item) => {
                  return (
                    <span
                      className={`distance-bar ${item.statusClass} ${
                        item.startsRight ? "is-positive" : "is-negative"
                      }`}
                      key={item.key}
                      style={{
                        left: item.startsRight ? "50%" : `${50 - item.width}%`,
                        top: `${item.top}px`,
                        width: `${item.width}%`,
                      }}
                    >
                      <strong>{item.label}</strong>
                    </span>
                  );
                })}
              </div>
            </div>
          );
        })}
      </div>
      <div className="distance-axis-scale" aria-hidden="true">
        <span />
        <div className="distance-axis-ticks">
          {axisTicks.map((tick) => (
            <span key={tick}>{formatAxisTick(tick)}</span>
          ))}
        </div>
      </div>
      <p className="distance-axis-label">{t("dashboard.distanceAxisLabel")}</p>
    </div>
  );
}

function DataTable({
  targets,
  samples,
  selectedTarget,
  onTargetSelect,
  language = DEFAULT_LANGUAGE,
  t = createTranslator(DEFAULT_LANGUAGE),
}) {
  if (!targets.length || !samples.length) {
    return <p className="muted">{t("dashboard.noTableData")}</p>;
  }

  return (
    <div className="data-table-shell">
      <div className="table-scroll">
        <table className="data-table">
          <thead>
            <tr>
              <th>{t("dashboard.useTarget")}</th>
              {samples.map((sample) => (
                <th key={sample.sample_id} title={sample.display_name}>
                  {truncateMiddle(sample.display_name, UI_TEXT_LIMITS.tableHeader)}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {targets.map((target) => {
              const isActive = target === selectedTarget;
              return (
                <tr
                  className={isActive ? "is-active" : ""}
                  key={target}
                  onClick={() => onTargetSelect?.(target)}
                >
                  <td>{target}</td>
                  {samples.map((sample) => {
                    const value = sample.scores?.[target];
                    return (
                      <td className="number" key={sample.sample_id}>
                        {value == null ? "-" : `${Number(value * 100).toLocaleString(getLocale(language), { maximumFractionDigits: 1 })}%`}
                      </td>
                    );
                  })}
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}


export default AnalysePage;
