import type { TutorialCourse } from "../types";

export const levelsEn: TutorialCourse["levels"] = {
  basic: {
    label: "Basic",
    description: "An introduction to the architecture of Vector Trading Harness, bar-based quant thinking and your first backtest.",
  },
  intermediate: {
    label: "Intermediate",
    description: "Tuning parameters, guarding against overfitting, setting up paper trading, connectors and execution algorithms.",
  },
  advanced: {
    label: "Advanced",
    description: "CLI automation through JSON schemas, managing a force of bots and schedules, and extending ExecutionAlgo and venues.",
  },
};

export const topicsEn: TutorialCourse["topics"] = {
  platform: {
    label: "Platform and architecture",
    description: "The Rust core, storage, the vth CLI, JSON schemas, bots and venue integration.",
  },
  quant: {
    label: "Quant theory and thinking",
    description: "Bar-based modelling, causality, performance metrics, splitting data and optimization techniques.",
  },
  usage: {
    label: "Practice and operations",
    description: "The working routine from preparing data and running backtests to paper trading and sending orders to a real exchange.",
  },
};
