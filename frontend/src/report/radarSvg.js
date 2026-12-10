import { RADAR_APPLICATION_ZONES, RADAR_GRID_LEVELS } from "../radarZones";
import { hasNoMeasuredCriteria } from "../transparency";
import { getChartPalette, truncateEnd } from "../utils";
import { clampUnitScore, escapeHtml, reportHexColor } from "./html";

export function getReportTargetNames(targets = [], targetSummaries = []) {
  const names = targets.length ? targets : targetSummaries.map((summary) => summary.name);
  return [...new Set(names.filter(Boolean))];
}

export function getReportSampleScore(sample, targetName, targetSummaries = []) {
  if (sample?.scores && sample.scores[targetName] != null) {
    return clampUnitScore(sample.scores[targetName]);
  }
  const summary = targetSummaries.find((item) => item.name === targetName);
  const match = summary?.values?.find((item) => item.sample?.sample_id === sample?.sample_id);
  return clampUnitScore(match?.value);
}

// Radar labels used to be middle-truncated to 16 characters, which turned both
// "Bomengrond+ op zandgrond" and "Bomengrond+ op kleigrond" into
// "Bomengro...grond". Wrap on words instead so every axis stays readable.
function wrapReportLabel(value, maxChars = 14, maxLines = 2) {
  const words = String(value || "").split(/\s+/).filter(Boolean);
  const lines = [];
  words.forEach((word) => {
    const last = lines[lines.length - 1];
    if (last && `${last} ${word}`.length <= maxChars) {
      lines[lines.length - 1] = `${last} ${word}`;
    } else {
      lines.push(word);
    }
  });
  if (lines.length > maxLines) {
    const kept = lines.slice(0, maxLines);
    kept[maxLines - 1] = truncateEnd(lines.slice(maxLines - 1).join(" "), maxChars + 4);
    return kept;
  }
  return lines;
}

// One radar per sample, laid out in a grid: overlaid polygons cover each other
// past two or three samples, so the report compares shapes side by side on the
// same axes and zones instead.
export function buildReportRadarCharts({ targets, samples, targetSummaries, colors, t }) {
  const chartTargets = getReportTargetNames(targets, targetSummaries);
  if (chartTargets.length < 2 || !samples.length) {
    return "";
  }
  const palette = getChartPalette();
  const cards = samples
    .map((sample, index) => {
      const color = reportHexColor(colors[sample.sample_id], "") || reportHexColor(palette[index % palette.length]);
      return buildReportRadarSvg({ chartTargets, sample, color, targetSummaries, t });
    })
    .join("");
  const zoneLegend = RADAR_APPLICATION_ZONES
    .map((zone) => `<span><i style="background:${zone.legendColor};border-color:${zone.legendColor}"></i>${escapeHtml(t(`dashboard.radarZone.${zone.key}`))}</span>`)
    .join("");
  return `
    <div class="report-radar-grid${samples.length === 1 ? " is-single" : ""}">${cards}</div>
    <div class="radar-zone-legend">${zoneLegend}</div>
  `;
}

function buildReportRadarSvg({ chartTargets, sample, color, targetSummaries, t }) {
  const size = 560;
  const center = size / 2;
  const radius = 140;
  const angleFor = (index) => -Math.PI / 2 + (index / chartTargets.length) * Math.PI * 2;
  const pointFor = (index, value) => {
    const angle = angleFor(index);
    const distance = radius * clampUnitScore(value);
    return [
      center + Math.cos(angle) * distance,
      center + Math.sin(angle) * distance,
    ];
  };
  const outerPointForAngle = (angle) => [
    center + Math.cos(angle) * radius,
    center + Math.sin(angle) * radius,
  ];
  const sectorPath = (startIndex, endIndex) => {
    const slice = (Math.PI * 2) / chartTargets.length;
    const startAngle = angleFor(startIndex) - slice / 2;
    const boundedEndIndex = Math.min(endIndex, chartTargets.length - 1);
    const endAngle = angleFor(boundedEndIndex) + slice / 2;
    const [startX, startY] = outerPointForAngle(startAngle);
    const [endX, endY] = outerPointForAngle(endAngle);
    const largeArc = endAngle - startAngle > Math.PI ? 1 : 0;
    return `M ${center} ${center} L ${startX.toFixed(1)} ${startY.toFixed(1)} A ${radius} ${radius} 0 ${largeArc} 1 ${endX.toFixed(1)} ${endY.toFixed(1)} Z`;
  };
  const pointsString = (points) => points.map(([x, y]) => `${x.toFixed(1)},${y.toFixed(1)}`).join(" ");

  const zones = RADAR_APPLICATION_ZONES
    .filter((zone) => zone.start < chartTargets.length)
    .map((zone) => {
      const end = Math.min(zone.end, chartTargets.length - 1);
      return `<path class="radar-zone" d="${sectorPath(zone.start, end)}" fill="${zone.color}" />`;
    })
    .join("");
  const grid = RADAR_GRID_LEVELS
    .map((level) => `<circle class="radar-grid" cx="${center}" cy="${center}" r="${(radius * level).toFixed(1)}" />`)
    .join("");
  const spokes = chartTargets
    .map((_, index) => {
      const angle = angleFor(index);
      const x = center + Math.cos(angle) * radius;
      const y = center + Math.sin(angle) * radius;
      return `<line class="radar-spoke" x1="${center}" y1="${center}" x2="${x.toFixed(1)}" y2="${y.toFixed(1)}" />`;
    })
    .join("");
  const tickLabels = RADAR_GRID_LEVELS
    .map((level) => {
      const x = center + 14;
      const y = center - radius * level;
      return `<text class="radar-tick-label" x="${x.toFixed(1)}" y="${y.toFixed(1)}">${Math.round(level * 100)}%</text>`;
    })
    .join("");
  const labels = chartTargets
    .map((target, index) => {
      const angle = angleFor(index);
      const x = center + Math.cos(angle) * (radius + 26);
      const y = center + Math.sin(angle) * (radius + 26);
      const anchor = Math.abs(x - center) < 18 ? "middle" : x > center ? "start" : "end";
      const lines = wrapReportLabel(target);
      const lineHeight = 17;
      // Grow the block away from the plot: upwards above it, downwards below
      // it, centred on the label point at the sides.
      const firstY = y < center - 18
        ? y - (lines.length - 1) * lineHeight
        : y > center + 18
          ? y
          : y - ((lines.length - 1) * lineHeight) / 2;
      const tspans = lines
        .map((line, lineIndex) => `<tspan x="${x.toFixed(1)}" y="${(firstY + lineIndex * lineHeight).toFixed(1)}">${escapeHtml(line)}</tspan>`)
        .join("");
      // No measured criterion: the point sits at the centre like a 0, so the
      // label is greyed and says why instead.
      const noData = hasNoMeasuredCriteria(sample?.coverage?.[target]);
      const title = noData ? `${target}: ${t("transparency.noData")}` : target;
      return `<text class="radar-label${noData ? " is-no-data" : ""}" text-anchor="${anchor}" dominant-baseline="middle"><title>${escapeHtml(title)}</title>${tspans}${noData ? " –" : ""}</text>`;
    })
    .join("");
  const points = chartTargets.map((target, index) => pointFor(index, getReportSampleScore(sample, target, targetSummaries)));
  const dots = points
    .map(([x, y], index) =>
      hasNoMeasuredCriteria(sample?.coverage?.[chartTargets[index]])
        ? ""
        : `<circle cx="${x.toFixed(1)}" cy="${y.toFixed(1)}" r="2.6" fill="${color}" />`,
    )
    .join("");
  const series = `<g><polygon class="radar-series" points="${pointsString(points)}" fill="${color}" stroke="${color}" />${dots}</g>`;
  // Labels sit at radius + 26 and wrap to two lines, so the plot only needs
  // that much height; a square canvas left a wide empty band above and below.
  const labelReach = radius + 56;
  return `
    <div class="report-radar-card">
      <strong class="radar-title"><i style="background:${color}"></i>${escapeHtml(sample.display_name)}</strong>
      <svg viewBox="0 ${center - labelReach} ${size} ${labelReach * 2}" role="img" aria-label="${escapeHtml(`${t("dashboard.suitabilityProfile")}: ${sample.display_name}`)}">
        ${zones}
        ${grid}
        ${spokes}
        ${tickLabels}
        ${series}
        ${labels}
      </svg>
    </div>
  `;
}
