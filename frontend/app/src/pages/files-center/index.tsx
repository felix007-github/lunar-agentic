import React from "react";
import Loading from "@/components/Loading";
import { InboxOutlined, UploadOutlined } from "@ant-design/icons";
import { Pagination, Table, Upload } from "antd";
import type { UploadFile, UploadProps } from "antd";
import {
  WtLogo,
  WtIcon,
  WtModal,
  WtButton,
  WtNotificationService
} from "@mache-hangar/components/react";
import { tableColumns } from "./render.template";
import type { DataType } from "@/model/FilesCenter";
import { useAppDispatch, useAppSelector } from "@/store/hooks";
import { fetchFileList } from "@/store/slices/filesCenterSlice";
import { createReviewCase, deleteReviewCase, uploadFiles } from "@/api/task";
import "./index.scss";

const { Dragger } = Upload;

const Home: React.FC = () => {
  const dispatch = useAppDispatch();
  const [uploading, setUploading] = React.useState(false);
  const [isUploadOpen, setIsUploadOpen] = React.useState(false);
  const [uploadFileList, setUploadFileList] = React.useState<UploadFile[]>([]);
  const total = useAppSelector((state) => state.filesCenter?.total ?? 0);
  const loading = useAppSelector((state) => state.filesCenter?.loading);
  const tabledata: DataType[] = useAppSelector((state) => state.filesCenter?.tabledata ?? []);

  const [page, setPage] = React.useState(1);
  const [size, setSize] = React.useState(10);

  React.useEffect(() => {
    dispatch(fetchFileList({ page, size }));
  }, [dispatch, page, size]);

  const handleNavigate = (path: string, id: string) => {
    window.open(`${path}/${id}`, "_blank", "noopener,noreferrer");
  };

  const handleDelete = async (record: DataType) => {
    const res = await deleteReviewCase(record.id);
    if (!res.success) {
      WtNotificationService.error(res.message || "Delete failed.");
      return;
    }

    WtNotificationService.success("Deleted.");
    const nextPage = tabledata.length === 1 && page > 1 ? page - 1 : page;
    if (nextPage !== page) {
      setPage(nextPage);
      return;
    }
    dispatch(fetchFileList({ page: nextPage, size }));
  };

  const columns = tableColumns({ handleNavigate, handleDelete, page, size });

  const uploadProps: UploadProps = {
    multiple: true,
    fileList: uploadFileList,
    beforeUpload: () => false,
    onChange(info) {
      setUploadFileList(info.fileList);
    },
    onRemove(file) {
      setUploadFileList((prev) => prev.filter((item) => item.uid !== file.uid));
    },
  };

  const handleUploadConfirm = async () => {
    if (!uploadFileList.length) {
      WtNotificationService.warning("Please select at least one file.");
      return;
    }

    const selectedFiles: File[] = [];
    uploadFileList.forEach((file) => {
      if (file.originFileObj) {
        selectedFiles.push(file.originFileObj);
      }
    });

    if (!selectedFiles.length) {
      WtNotificationService.warning("No valid local files selected.");
      return;
    }

    setUploading(true);
    try {
      const uploadRes = await uploadFiles(selectedFiles);
      if (!uploadRes.success) {
        WtNotificationService.error(uploadRes.message || "Upload failed.");
        return;
      }

      const uploadedFiles = uploadRes.data?.files ?? [];
      const skippedFiles = uploadRes.data?.skipped ?? [];
      const pdfFile = uploadedFiles.find((file) => file.content_type === "application/pdf");
      const htmlFile = uploadedFiles.find((file) => file.content_type === "text/html");

      if (skippedFiles.length) {
        WtNotificationService.warning(`Skipped ${skippedFiles.length} unsupported file(s).`);
      }

      if (!pdfFile || !htmlFile) {
        WtNotificationService.warning("Please upload one PDF and one HTML file to create a review case.");
        return;
      }

      const caseRes = await createReviewCase(pdfFile.file_id, htmlFile.file_id);
      if (!caseRes.success) {
        WtNotificationService.error(caseRes.message || "Failed to create review case.");
        return;
      }
      WtNotificationService.success("Review case created.");
      setUploadFileList([]);
      setIsUploadOpen(false);
      dispatch(fetchFileList({ page, size }));
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="files-center-container flex">
      <div className="left-side flex">
        <div className="logo-box">
          <WtLogo size={35} environment="dev" text=""></WtLogo>
        </div>
        <div className="menu-item active">
          <WtIcon name="assignment" size="26px"></WtIcon>
          <span>Files</span>
        </div>
      </div>
      <div className="right-side">
        <div className="top-header">
          <span className="header-title">Files Center</span>
          <WtButton
            type="primary"
            size="small"
            onClick={() => setIsUploadOpen(true)}
          >
            <UploadOutlined size={20} slot="before" />
            Upload
          </WtButton>
        </div>
        <div className="content">
          <div className="table-area">
            <Table<DataType>
              columns={columns}
              dataSource={tabledata}
              loading={{
                spinning: !!loading,
                indicator: <Loading />,
              }}
              rowClassName={(_, index) =>
                index % 2 === 1 ? "table-row-even" : ""
              }
              pagination={false}
              tableLayout="auto"
              scroll={{ x: "max-content" }}
            />
          </div>
          <div className="pagination-container flex col-center row-center">
            <Pagination
              total={total}
              pageSize={size}
              current={page}
              showTotal={(total) => `Total ${total}`}
              showSizeChanger={true}
              showQuickJumper
              onChange={(page, size) => {
                setPage(page);
                setSize(size);
              }}
            />
          </div>
        </div>
      </div>
      <WtModal
        open={isUploadOpen}
        showOverlay={true}
        titleText={"Upload Files"}
        onUpdateModelValue={(event) => setIsUploadOpen(event.detail)}
      >
        <div slot="content" className="upload-modal-content">
          <Dragger {...uploadProps}>
            <p className="ant-upload-drag-icon">
              <InboxOutlined />
            </p>
            <p className="ant-upload-text">Click or drag files to this area to upload</p>
            <p className="ant-upload-hint">
              Selected files will stay here until the upload API is connected.
            </p>
          </Dragger>
        </div>
        <div slot="footer" className="button-stack">
          <WtButton size="medium" plain onClick={() => setIsUploadOpen(false)}>
            Cancel
          </WtButton>
          <WtButton size="medium" onClick={handleUploadConfirm}>
            {uploading ? "Uploading..." : "Upload"}
          </WtButton>
        </div>
      </WtModal>
    </div>
  );
};

export default Home;
