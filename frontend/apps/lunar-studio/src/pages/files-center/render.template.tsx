import { WtIcon, WtTooltip } from "@mache-hangar/components/react";
import { Popconfirm } from "antd";
import type { DataType } from "@/model/FilesCenter";
import { getColumns } from "./config";
export const tableColumns = (params: {
  handleNavigate: (path: string, id: string) => void;
  handleDelete: (record: DataType) => void;
  page: number;
  size: number;
}) => {
  const { handleNavigate, handleDelete, page, size } = params;
  return getColumns({
    id: (id: string, record: DataType) => (
      <div
        className="task-id"
        title={id}
        onClick={() => handleNavigate("/" + record.type, record.id)}
      >
        {id}
      </div>
    ),
    created_at: ({ time }: { time: string }) => (
      time ? <div className="time-show flex col-center">
        <div className="time">
          {time.split(" ")[0]}
          <br />
          {time.split(" ")[1]}
        </div>
      </div> : "/"
    ),
    updated_at: ({ time }: { time: string }) => (
      time ? <div className="time-show flex col-center">
        <div className="time">
          {time.split(" ")[0]}
          <br />
          {time.split(" ")[1]}
        </div>
      </div> : "/"
    ),
    action: (_: unknown, record: DataType) => (
      <div className="action-icons flex">
        <WtTooltip content="View">
          <WtIcon
            name="remove_red_eye"
            size="20px"
            onClick={() => handleNavigate("/" + record.type, record.id)}
          ></WtIcon>
        </WtTooltip>
        <WtTooltip content="Human Loop">
          <WtIcon
            name="dashboard"
            size="20px"
            onClick={() => handleNavigate("/human-loop", record.id)}
          ></WtIcon>
        </WtTooltip>
        <Popconfirm
          title="Delete files"
          description="Delete this PDF and HTML?"
          okText="Delete"
          cancelText="Cancel"
          okButtonProps={{ danger: true }}
          onConfirm={() => handleDelete(record)}
        >
          <span className="action-icon-delete">
            <WtIcon
              name="delete_outline"
              size="20px"
            ></WtIcon>
          </span>
        </Popconfirm>
      </div>
    ),
    custom: (_a: string) => <div className="custom-text">{_a || "/"}</div>,
  }, { page, size });
};
