export interface ChunkPageImage {
  page_number: number;
  page_role?: string;
  width?: number;
  height?: number;
  image_url: string;
}

export interface ReviewPageImage extends ChunkPageImage {
  chunk_id: string;
  has_issue?: boolean;
}

export interface PageJumpTarget {
  pageNumber: number;
  token: number;
}
