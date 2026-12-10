import { FilterOutlined, SearchOutlined } from "@ant-design/icons";
import { Button, Input, Popover, type InputRef } from "antd";
import { useRef, useState } from "react";

export function LibraryTextFilter({ title, inputLabel, placeholder, value, onChange }: Readonly<{
  title: string;
  inputLabel: string;
  placeholder: string;
  value: string;
  onChange: (value: string) => void;
}>) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState(value);
  const input = useRef<InputRef>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const triggerLabel = `按${title}筛选`;

  function close() {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }

  function apply(next: string) {
    onChange(next.trim());
    close();
  }

  return <span className="library-column-filter">
    <span>{title}</span>
    <Popover arrow={false} destroyOnHidden trigger="click" placement="bottomLeft" open={open}
      onOpenChange={next => {
        if (next) setDraft(value);
        setOpen(next);
      }}
      afterOpenChange={shown => { if (shown) input.current?.focus({ cursor: "end", preventScroll: true }); }}
      content={<form className="library-text-filter" role="dialog" aria-label={`筛选${title}`}
        onSubmit={event => { event.preventDefault(); apply(draft); }}
        onKeyDown={event => {
          if (event.key !== "Escape") return;
          event.preventDefault();
          event.stopPropagation();
          close();
        }}>
        <Input ref={input} aria-label={inputLabel} placeholder={placeholder} maxLength={200}
          value={draft} onChange={event => setDraft(event.target.value)} />
        <div className="library-filter-actions">
          <Button size="small" disabled={!draft && !value} onClick={() => apply("")}>清除</Button>
          <Button type="primary" size="small" htmlType="submit">筛选</Button>
        </div>
      </form>}>
      <button ref={trigger} type="button" className="library-column-filter__trigger"
        title={triggerLabel} aria-label={triggerLabel} aria-haspopup="dialog" aria-expanded={open} data-active={Boolean(value)}>
        <SearchOutlined aria-hidden="true" />
      </button>
    </Popover>
  </span>;
}

export function LibraryCheckboxFilter<T extends string>({ title, options, value, onChange, searchLabel }: Readonly<{
  title: string;
  options: readonly { value: T; label: string }[];
  value?: readonly T[];
  onChange: (value?: readonly T[]) => void;
  searchLabel?: string;
}>) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<readonly T[]>(value ?? []);
  const [search, setSearch] = useState("");
  const searchInput = useRef<InputRef>(null);
  const firstOption = useRef<HTMLInputElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const triggerLabel = `按${title}筛选`;
  const query = search.trim().toLowerCase();
  const visibleOptions = query ? options.filter(({ label }) => label.toLowerCase().includes(query)) : options;

  function close() {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }

  function toggle(option: T) {
    setDraft(current => current.includes(option) ? current.filter(item => item !== option) : [...current, option]);
  }

  return <span className="library-column-filter">
    <span>{title}</span>
    <Popover arrow={false} destroyOnHidden trigger="click" placement="bottomLeft" open={open}
      onOpenChange={next => {
        if (next) {
          setDraft(value ?? []);
          setSearch("");
        }
        setOpen(next);
      }}
      afterOpenChange={shown => {
        if (shown) (searchInput.current ?? firstOption.current)?.focus({ preventScroll: true });
      }}
      content={<form className={searchLabel ? "library-checkbox-filter library-checkbox-filter--searchable" : "library-checkbox-filter"}
        role="dialog" aria-label={`筛选${title}`}
        onSubmit={event => {
          event.preventDefault();
          onChange(draft.length ? draft : undefined);
          close();
        }}
        onKeyDown={event => {
          if (event.key !== "Escape") return;
          event.preventDefault();
          event.stopPropagation();
          close();
        }}>
        {searchLabel && <Input ref={searchInput} aria-label={searchLabel} placeholder={searchLabel} allowClear
          value={search} onChange={event => setSearch(event.target.value)} />}
        <div className="library-checkbox-filter__options">
          {visibleOptions.map(({ value: option, label }, index) => <label key={option}>
            <input ref={index === 0 ? firstOption : undefined} type="checkbox"
              checked={draft.includes(option)} onChange={() => toggle(option)} />
            <span title={label}>{label}</span>
          </label>)}
          {visibleOptions.length === 0 && <p role="status">{query ? `没有匹配的${title}` : `暂无${title}`}</p>}
        </div>
        <div className="library-filter-actions">
          <Button size="small" disabled={draft.length === 0} onClick={() => setDraft([])}>清除</Button>
          <Button type="primary" size="small" htmlType="submit">筛选</Button>
        </div>
      </form>}>
      <button ref={trigger} type="button" className="library-column-filter__trigger" title={triggerLabel}
        aria-label={triggerLabel} aria-haspopup="dialog" aria-expanded={open} data-active={Boolean(value?.length)}>
        <FilterOutlined aria-hidden="true" />
      </button>
    </Popover>
  </span>;
}
