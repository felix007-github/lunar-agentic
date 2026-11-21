import { type TableProps } from "antd";
import type { DocumentListRow } from "@/types/documents";
import type { ReactNode } from "react";

type ColumnRenderers = {
  id: (id: string, record: DocumentListRow) => ReactNode;
  created_at: (value: DocumentListRow["created_at"]) => ReactNode;
  updated_at: (value: DocumentListRow["updated_at"]) => ReactNode;
  action: (value: unknown, record: DocumentListRow) => ReactNode;
  custom: (value: string) => ReactNode;
};

export const getColumns = (
  renders: ColumnRenderers,
  pagination: { page: number; size: number },
): TableProps<DocumentListRow>["columns"] => {
  const columns: TableProps<DocumentListRow>["columns"] = [
    {
      title: "Index",
      key: "index",
      width: 80,
      align: "center",
      render: (_value, _record, index) => (pagination.page - 1) * pagination.size + index + 1,
    },
    {
      title: "ID",
      dataIndex: "id",
      width: 300,
      render: renders.id,
    },
    {
      title: "PDF Name",
      dataIndex: "fileName",
    },
    {
      title: "HTML Name",
      dataIndex: "htmlName",
    },
    {
      title: "Created Time",
      dataIndex: "created_at",
      width: 150,
      render: renders.created_at,
    },
    {
      title: "Updated Time",
      dataIndex: "updated_at",
      width: 150,
      render: renders.updated_at,
    },
    {
      title: "Action",
      align: "center",
      width: 130,
      fixed: "right",
      render: renders.action,
    },
  ];
  columns.map((col) => {
    if (!col.render) {
      col.render = (text) => renders.custom(text);
    }
  });
  return columns;
};
