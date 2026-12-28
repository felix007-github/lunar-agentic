import React from "react";
import { useNavigate } from "react-router-dom";
import Loading from "@/components/common/loading";
import { InboxOutlined, SyncOutlined, UploadOutlined } from "@ant-design/icons";
import { Alert, ConfigProvider, Form, Modal, Pagination, Select, Table, Upload } from "antd";
import type { ThemeConfig, UploadFile, UploadProps } from "antd";
import { notify } from "@/utils/notifications";
import { UiButton } from "@/components/common/UiButton";
import { LibraryRenameDialog } from "@/components/library/LibraryRenameDialog";
import { workspaceSurfaceTheme } from "@/assets/styles/workspace-theme";
import { canEditDocuments } from "@/auth/types";
import { useAuth } from "@/auth/useAuth";
import { tableColumns } from "@/components/tables/document-columns";
import type { DocumentListRow } from "@/types/documents";
import type { LibraryDocumentType, LibraryDocumentTypeFilter, LibraryIntakeSourceFilter } from "@/types/library";
import { libraryDocumentTypeOptions } from "@/models/library-document-types";
import { getHumanLoopPath } from "@/models/library-review";
import { useAppDispatch, useAppSelector } from "@/hooks/useStore";
import { useLibraryIndexStatus } from "@/hooks/useLibraryIndexStatus";
import { fetchFileList, removeDeletedRow } from "@/store/slices/documents-slice";
import { downloadLibraryItem, libraryApi } from "@/services/library-api";
import { sessionRequestSignal } from "@/services/authenticated-fetch.mjs";
import "@/assets/styles/pages/document-library.scss";

const { Dragger } = Upload;
const libraryTheme: ThemeConfig = {
  ...workspaceSurfaceTheme,
  components: {
    Table: {
      headerBg: "#f0f2ec",
      rowHoverBg: "#edf2eb",
      borderColor: "#dce2da",
      cellPaddingBlock: 10,
      cellPaddingInline: 5,
    },
  },
};

export default function DocumentLibraryPage() {
  const dispatch = useAppDispatch();
  const navigate = useNavigate();
  const { user } = useAuth();
  const mayEdit = canEditDocuments(user);
  const lifetime = React.useRef<AbortController | null>(null);
  const uploadInFlight = React.useRef(false);
  const [modal, modalContext] = Modal.useModal();
  const [uploadForm] = Form.useForm<{ documentType: LibraryDocumentType }>();
  const [uploading, setUploading] = React.useState(false);
  const [importing, setImporting] = React.useState(false);
  const [isUploadOpen, setIsUploadOpen] = React.useState(false);
  const [uploadFileList, setUploadFileList] = React.useState<UploadFile[]>([]);
  const [renameItem, setRenameItem] = React.useState<DocumentListRow>();
  const [warnings, setWarnings] = React.useState<string[]>([]);
  const [page, setPage] = React.useState(1);
  const [size, setSize] = React.useState(10);
  const [idFilter, setIdFilter] = React.useState("");
  const [titleFilter, setTitleFilter] = React.useState("");
  const [uploaderFilter, setUploaderFilter] = React.useState<readonly string[]>();
  const [documentTypeFilter, setDocumentTypeFilter] = React.useState<readonly LibraryDocumentTypeFilter[]>();
  const [intakeSourceFilter, setIntakeSourceFilter] = React.useState<readonly LibraryIntakeSourceFilter[]>();
  const [refresh, setRefresh] = React.useState(0);
  const [refreshAfterReview, setRefreshAfterReview] = React.useState(false);
  const { total, loading, tabledata = [], uploaderNames, error } = useAppSelector(state => state.filesCenter);
  const indexStatus = useLibraryIndexStatus(tabledata, user?.id);

  React.useEffect(() => {
    const controller = new AbortController();
    lifetime.current = controller;
    return () => controller.abort();
  }, []);

  React.useEffect(() => {
    const request = dispatch(fetchFileList({
      page, size, id: idFilter || undefined, title: titleFilter || undefined,
      uploader_name: uploaderFilter,
      document_type: documentTypeFilter, intake_source: intakeSourceFilter,
    }));
    return () => { request.abort(); };
  }, [dispatch, page, size, idFilter, titleFilter, uploaderFilter, documentTypeFilter, intakeSourceFilter, refresh, mayEdit]);

  React.useEffect(() => {
    if (!refreshAfterReview) return;
    function refreshAfterReturning() {
      setRefreshAfterReview(false);
      setRefresh(value => value + 1);
    }

    window.addEventListener("focus", refreshAfterReturning, { once: true });
    return () => window.removeEventListener("focus", refreshAfterReturning);
  }, [refreshAfterReview]);

  function reload() { setRefresh(value => value + 1); }
  const closeRename = React.useCallback(() => setRenameItem(undefined), []);

  const confirmDelete = React.useCallback(async (record: DocumentListRow) => {
    if (!record.canDelete) return;
    const htmlDocument = record.fileType === "text/html";
    const description = <>将从共享 Data Bank 删除“{record.title || record.filename}”。
      {htmlDocument && "该文档的聊天记录也会永久删除。"}
    </>;
    const confirmation = modal.confirm({
      title: "删除此资料？",
      content: description,
      okText: "删除资料",
      cancelText: "取消",
      okButtonProps: { danger: true },
      async onOk() {
        const signal = sessionRequestSignal();
        confirmation.update({ content: description });
        try {
          const result = await libraryApi.delete(record.id, signal);
          if (signal.aborted) return;
          if (!result.success) throw new Error(result.message || "删除失败，请重试。");
          dispatch(removeDeletedRow(record.id));
          notify.success("资料已删除。");
          if (tabledata.length === 1 && page > 1) setPage(page - 1);
          else setRefresh(value => value + 1);
        } catch (error) {
          if (signal.aborted) return;
          const message = error instanceof Error ? error.message : "删除失败，请重试。";
          confirmation.update({
            content: <>{description}<Alert type="error" role="alert" message={message} /></>,
          });
          throw error;
        }
      },
    });
    await confirmation;
  }, [dispatch, modal, page, tabledata.length]);

  const openMaterial = React.useCallback((record: DocumentListRow) => {
    const isPdf = record.fileType === "application/pdf";
    if (!isPdf && record.canEdit) setRefreshAfterReview(true);
    const url = isPdf ? libraryApi.pdfPreviewUrl(record.id) : getHumanLoopPath(record.id);
    window.open(url, "_blank", "noopener,noreferrer");
  }, []);

  const columns = tableColumns({
    idFilter,
    titleFilter,
    uploaderFilter,
    uploaderNames,
    documentTypeFilter,
    intakeSourceFilter,
    indexStatuses: indexStatus.statuses,
    indexRetrying: indexStatus.retrying,
    onRetryIndex: record => { void indexStatus.retryIndex(record); },
    onIdFilter: value => { setIdFilter(value); setPage(1); },
    onTitleFilter: value => { setTitleFilter(value); setPage(1); },
    onUploaderFilter: value => { setUploaderFilter(value); setPage(1); },
    onDocumentTypeFilter: value => { setDocumentTypeFilter(value); setPage(1); },
    onIntakeSourceFilter: value => { setIntakeSourceFilter(value); setPage(1); },
    onAsk: record => { void navigate({ pathname: "/assistant", search: new URLSearchParams({ libraryItemId: record.id }).toString() }); },
    onDownload: record => { void downloadLibraryItem(record).catch(failure => notify.error(failure instanceof Error ? failure.message : "下载失败，请重试。")); },
    onOpen: openMaterial,
    onRename: record => { if (record.canRename === true) setRenameItem(record); },
    onDelete: record => { void confirmDelete(record); },
  });

  const uploadProps: UploadProps = {
    multiple: true, accept: ".pdf,.html,.htm", fileList: uploadFileList, beforeUpload: () => false,
    onChange: info => setUploadFileList(info.fileList),
    onRemove: file => { setUploadFileList(previous => previous.filter(item => item.uid !== file.uid)); },
  };

  async function upload() {
    const controller = lifetime.current;
    if (uploadInFlight.current || !controller || controller.signal.aborted) return;
    const signal = sessionRequestSignal(controller.signal);
    const files = uploadFileList.flatMap(file => file.originFileObj ? [file.originFileObj] : []);
    if (!files.length) { notify.warning("请选择 PDF 或 HTML 文件。"); return; }
    let documentType: LibraryDocumentType;
    try { ({ documentType } = await uploadForm.validateFields()); }
    catch { uploadForm.scrollToField("documentType", { focus: true }); return; }
    if (uploadInFlight.current || signal.aborted) return;
    uploadInFlight.current = true;
    setUploading(true);
    try {
      const result = await libraryApi.upload(files, documentType, signal);
      if (signal.aborted) return;
      if (!result.success || !result.data) {
        notify.error(result.message || "上传失败，请重试。");
        return;
      }
      const skipped = result.data.skipped ?? [];
      setWarnings(skipped.map(file => file.filename + "：" + file.reason));
      if (skipped.length) notify.warning(skipped[0].filename + "：" + skipped[0].reason);
      if (result.data.items.length) {
        notify.success("已将 " + result.data.items.length + " 份资料加入 Data Bank。");
        setUploadFileList([]);
        uploadForm.resetFields();
        setIsUploadOpen(false);
        if (page !== 1 || idFilter || titleFilter || uploaderFilter || documentTypeFilter || intakeSourceFilter) {
          setPage(1);
          setIdFilter("");
          setTitleFilter("");
          setUploaderFilter(undefined);
          setDocumentTypeFilter(undefined);
          setIntakeSourceFilter(undefined);
        } else reload();
      }
    } catch (failure) {
      if (!signal.aborted) notify.error(failure instanceof Error ? failure.message : "上传失败，请重试。");
    } finally {
      uploadInFlight.current = false;
      if (!signal.aborted) setUploading(false);
    }
  }

  async function syncExisting() {
    const controller = lifetime.current;
    if (importing || !controller || controller.signal.aborted) return;
    const signal = sessionRequestSignal(controller.signal);
    setImporting(true);
    try {
      const result = await libraryApi.import(signal);
      if (signal.aborted) return;
      if (!result.success || !result.data) {
        notify.error(result.message || "同步失败，请重试。");
        return;
      }
      notify.success(`已同步 ${result.data.files} 份文档。`);
      reload();
    } catch (failure) {
      if (!signal.aborted) notify.error(failure instanceof Error ? failure.message : "同步失败，请重试。");
    } finally {
      if (!signal.aborted) setImporting(false);
    }
  }

  return <ConfigProvider theme={libraryTheme}>
    {modalContext}
    <div className="files-center-container flex">
      <div className="right-side">
        <header className="workspace-header top-header">
          <div className="library-page-heading"><p>RESOURCE LIBRARY</p><h1 className="header-title">Data Bank</h1></div>
          <div className="library-header-actions">
            <UiButton type="primary" size="small" onPress={() => setIsUploadOpen(true)}><UploadOutlined slot="before" />Upload</UiButton>
            <UiButton size="small" plain loading={importing} disabled={importing} onPress={() => void syncExisting()}><SyncOutlined slot="before" />同步已有资料</UiButton>
          </div>
        </header>
        <div className="content">
          <div className="table-area">
            {error && <Alert className="library-feedback" type="error" showIcon message={error} />}
            {warnings.length > 0 && <Alert className="library-feedback" type="warning" showIcon closable onClose={() => setWarnings([])}
              message="部分资料未能上传" description={<ul>{warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>} />}
            <p className="library-table-hint">左右滑动表格，查看完整资料和操作。</p>
            <Table<DocumentListRow> rowKey="id" columns={columns} dataSource={tabledata}
              loading={{ spinning: loading, indicator: <Loading /> }}
              rowClassName={(_, index) => index % 2 === 1 ? "table-row-even" : ""}
              pagination={false} tableLayout="fixed" scroll={{ x: 1250 }} />
          </div>
          <div className="pagination-container flex col-center row-center">
            <Pagination total={total} pageSize={size} current={page} showTotal={value => "Total " + value}
              showSizeChanger showQuickJumper onChange={(next, nextSize) => { setPage(next); setSize(nextSize); }} />
          </div>
        </div>
      </div>
      <Modal className="library-upload-modal" open={isUploadOpen} title="上传资料" width={608} style={{ top: "20vh" }}
        closable={!uploading} maskClosable={!uploading} keyboard={!uploading}
        onCancel={() => { if (!uploading) setIsUploadOpen(false); }}
        footer={<div className="button-stack">
          <UiButton size="medium" plain disabled={uploading} onPress={() => setIsUploadOpen(false)}>Cancel</UiButton>
          <UiButton size="medium" disabled={uploading} loading={uploading} onPress={() => void upload()}>Upload</UiButton>
        </div>}>
        <Form form={uploadForm} name="library-upload" layout="vertical" className="upload-modal-content" disabled={uploading}>
          <Form.Item name="documentType" label="文档类型" rules={[{ required: true, message: "请选择文档类型。" }]}>
            <Select<LibraryDocumentType> aria-label="文档类型" aria-required="true" placeholder="请选择文档类型" options={libraryDocumentTypeOptions} />
          </Form.Item>
          <Dragger {...uploadProps} disabled={uploading}>
          <p className="ant-upload-drag-icon"><InboxOutlined /></p>
          <p className="ant-upload-text">点击或拖入 PDF、HTML 文件</p>
          <p className="ant-upload-hint">支持 PDF 和 HTML。每份文件单独入库，HTML 可在人工审核中编辑。</p>
        </Dragger></Form>
      </Modal>
      {renameItem && <LibraryRenameDialog key={renameItem.id} item={renameItem} onClose={closeRename} onRenamed={() => {
        setRenameItem(undefined); setPage(1); reload(); notify.success("资料名称已更新。");
      }} />}
    </div>
  </ConfigProvider>;
}
