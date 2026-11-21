import { LoadingStatus } from "@studio/utils/types";
export interface AppState {
  loading: boolean;
  enterList: {
    title: string;
    path: string;
    description: string;
    icon: string;
  }[]
}

export interface AamendmentState {
  sourceloading: LoadingStatus;
  targetloading: LoadingStatus;
  sourceContent: string;
  targetContent: string;
}

export interface DataCorrectionState {
  loading: LoadingStatus;
  content: string;
}

export interface aiAutoState {
  provision_content: string;
  amendment_note: string;
  link_type: string;
  effective_date: string;
}

export interface ACFormData {
  isPreselected?: boolean;
  id: string;
  source_enactment_norm_citation?: string;
  source_provision_designator?: Array<string>;
  target_provision_designator?: Array<string>;
  // available_date?: number | null;
  effective_date?: number | null | "TBA";
  inforce_status?: number;
  note_text?: string;
}

export interface AmendmentSubmitData {
  source_enactment_norm_citation: string,
  target_enactment_norm_citation: string,
  source_provision_designator: string[],
  target_provision_designator: string[],
  note_text: string,
  link_type: string,
  effect_type: string,
  uid: string[],
  target_pinpoints: string[],
  source_pinpoints: string[],
  amendment_commencement: {
      note_text: string,
      inforce_status: number,
      source_provision_designator: string[],
      target_provision_designator: string[],
      effective_date: number,
      source_enactment_norm_citation: string
    }[],
  content: string
}

// Annotation data interface (use in Compare)
export interface AnnotationData {
  note_text: string;
  AC_note_text: string[];
  link_type: string;
  target_pinpoints: string[];
  aid: string;
  annotation_link?: number[];
}
