import type { RevisionChangeJump } from "@lpcp/html-editor/core";
import { Select } from "antd";

type PdfChangeJumpSelectProps = {
  activePage?: number;
  changeJumps: RevisionChangeJump[];
  onJump: (item: RevisionChangeJump) => void;
};

export function PdfChangeJumpSelect({
  activePage,
  changeJumps,
  onJump,
}: PdfChangeJumpSelectProps) {
  const activeJump = changeJumps.find(
    (item) => item.page_number === activePage,
  );

  return (
    <div className="pdf-html-pdf-tools">
      <span className="page-header-tag">
        {changeJumps.length}
      </span>
      <Select
        className="pdf-html-change-jump-select"
        allowClear
        value={activeJump?.id}
        placeholder="Jump to changed page"
        optionLabelProp="label"
        onChange={(value) => {
          const item = changeJumps.find((entry) => entry.id === value);
          if (item) {
            onJump(item);
          }
        }}
        options={changeJumps.map((item) => {
          const resolved = Boolean(
            item.resolved || (item.add_count === 0 && item.del_count === 0),
          );

          return {
            value: item.id,
            label: `Page ${item.page_number}`,
            disabled: resolved,
            searchText: `Page ${item.page_number} add ${item.add_count} del ${item.del_count}`,
            title: `Page ${item.page_number}`,
            children: (
              <div
                className={`pdf-html-change-jump-option ${
                  resolved ? "pdf-html-change-jump-option--resolved" : ""
                }`}
              >
                <span>Page {item.page_number}</span>
                <span className="pdf-html-change-jump-option__meta">
                  <span className="pdf-html-count-pill pdf-html-count-pill--add">+{item.add_count}</span>
                  <span className="pdf-html-count-pill pdf-html-count-pill--del">-{item.del_count}</span>
                </span>
              </div>
            ),
          };
        })}
        optionRender={(option) => option.data.children}
        showSearch
        filterOption={(input, option) =>
          String(option?.searchText || "")
            .toLowerCase()
            .includes(input.toLowerCase())
        }
      />
    </div>
  );
}
