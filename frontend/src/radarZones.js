// Shared by the dashboard radar (Chart.js) and the report's SVG radar.
// `color` stays faint: these are background wedges sitting behind the plotted
// data. `legendColor` is the same hue at full strength, because a 0.11-alpha
// swatch in the legend rendered as four near-identical off-white chips.
export const RADAR_APPLICATION_ZONES = [
  { key: "ground", start: 0, end: 3, color: "rgba(80, 142, 218, 0.11)", borderColor: "rgba(80, 142, 218, 0.16)", legendColor: "rgb(80, 142, 218)" },
  { key: "dikes", start: 4, end: 6, color: "rgba(214, 154, 76, 0.12)", borderColor: "rgba(214, 154, 76, 0.18)", legendColor: "rgb(214, 154, 76)" },
  { key: "sandAggregate", start: 7, end: 11, color: "rgba(70, 158, 151, 0.11)", borderColor: "rgba(70, 158, 151, 0.17)", legendColor: "rgb(70, 158, 151)" },
  { key: "clayAggregate", start: 12, end: 14, color: "rgba(211, 118, 105, 0.11)", borderColor: "rgba(211, 118, 105, 0.17)", legendColor: "rgb(211, 118, 105)" },
];
export const RADAR_GRID_LEVELS = [0.2, 0.4, 0.6, 0.8, 1];
