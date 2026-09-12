import { type TableProps } from "antd";
import type { DataType } from "@/model/FilesCenter";

export const getColumns = (
  renders: any,
  pagination: { page: number; size: number },
): TableProps<DataType>["columns"] => {
  const columns: TableProps<DataType>["columns"] = [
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
