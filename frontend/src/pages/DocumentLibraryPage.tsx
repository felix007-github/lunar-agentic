import React from "react";
import Loading from "@/components/common/loading";
import { InboxOutlined, UploadOutlined } from "@ant-design/icons";
import { ConfigProvider, Modal, Pagination, Table, Upload } from "antd";
import type { ThemeConfig, UploadFile, UploadProps } from "antd";
import { WtNotificationService } from "@mache-hangar/components/react";
import { UiButton } from "../components/common/UiButton";
import { workspaceSurfaceTheme } from "../assets/styles/workspace-theme";
import { tableColumns } from "../components/tables/document-columns.tsx";
import type { DocumentListRow } from "@/types/documents";
import { useAppDispatch, useAppSelector } from "@/hooks/useStore";
import { fetchFileList } from "@/store/slices/documents-slice";
import { createReviewCase, deleteReviewCase, uploadFiles } from "@/services/documents-api";
import "../assets/styles/pages/document-library.scss";

const { Dragger } = Upload;

const libraryTheme: ThemeConfig = {
  ...workspaceSurfaceTheme,
  components: {
    Table: { headerBg: "#f0f2ec", rowHoverBg: "#edf2eb", borderColor: "#dce2da" },
  },
};

const DocumentLibraryPage: React.FC = () => {
  const dispatch = useAppDispatch();
  const [uploading, setUploading] = React.useState(false);
  const [isUploadOpen, setIsUploadOpen] = React.useState(false);
  const [uploadFileList, setUploadFileList] = React.useState<UploadFile[]>([]);
  const total = useAppSelector((state) => state.filesCenter?.total ?? 0);
  const loading = useAppSelector((state) => state.filesCenter?.loading);
  const tabledata: DocumentListRow[] = useAppSelector((state) => state.filesCenter?.tabledata ?? []);

  const [page, setPage] = React.useState(1);
  const [size, setSize] = React.useState(10);

  React.useEffect(() => {
    dispatch(fetchFileList({ page, size }));
  }, [dispatch, page, size]);

  const handleNavigate = (path: string, id: string) => {
    window.open(`${path}/${id}`, "_blank", "noopener,noreferrer");
  };

  const handleDelete = async (record: DocumentListRow) => {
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
    if (uploading) return;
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
    <ConfigProvider theme={libraryTheme}>
    <div className="files-center-container flex">
      <div className="right-side">
        <header className="workspace-header top-header">
          <div className="library-page-heading"><p>DOCUMENT WORKSPACE</p><h1 className="header-title">Files Center</h1></div>
          <UiButton
            type="primary"
            size="small"
            onPress={() => setIsUploadOpen(true)}
          >
            <UploadOutlined size={20} slot="before" />
            Upload
          </UiButton>
        </header>
        <div className="content">
          <div className="table-area">
            <Table<DocumentListRow>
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
      <Modal
        className="library-upload-modal"
        open={isUploadOpen}
        title="Upload Files"
        width={608}
        style={{ top: "20vh" }}
        onCancel={() => setIsUploadOpen(false)}
        footer={<div className="button-stack">
          <UiButton size="medium" plain onPress={() => setIsUploadOpen(false)}>
            Cancel
          </UiButton>
          <UiButton size="medium" disabled={uploading} loading={uploading} onPress={() => void handleUploadConfirm()}>
            {uploading ? "Uploading..." : "Upload"}
          </UiButton>
        </div>}
      >
        <div className="upload-modal-content">
          <Dragger {...uploadProps} disabled={uploading}>
            <p className="ant-upload-drag-icon">
              <InboxOutlined />
            </p>
            <p className="ant-upload-text">Click or drag files to this area to upload</p>
            <p className="ant-upload-hint">
              Select one PDF and one HTML file to create a document review case.
            </p>
          </Dragger>
        </div>
      </Modal>
    </div>
    </ConfigProvider>
  );
};

export default DocumentLibraryPage;
