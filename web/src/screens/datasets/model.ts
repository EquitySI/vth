import type { DatasetRow } from "../../design/contract/datasets";

// The list's own state (what was announced, which datasets a download just wrote). The rows come from useResource.

export interface DatasetsData {
  items: DatasetRow[];
}

export interface Announcement {
  tone: "success" | "info" | "danger";
  text: string;
}

export interface ListModel {
  announcement: Announcement | null;
  fresh: string[];
}

export type ListAction = { type: "announce"; announcement: Announcement } | { type: "fresh"; id: string } | { type: "dismiss" };

export const initialListModel = (): ListModel => ({ announcement: null, fresh: [] });

export function listReducer(model: ListModel, action: ListAction): ListModel {
  switch (action.type) {
    case "announce":
      return { ...model, announcement: action.announcement };
    case "fresh":
      return model.fresh.includes(action.id) ? model : { ...model, fresh: [...model.fresh, action.id] };
    case "dismiss":
      return { ...model, announcement: null };
  }
}

export const isEmptyData = (data: DatasetsData): boolean => data.items.length === 0;
