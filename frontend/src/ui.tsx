import type { FormEvent, ReactNode } from "react";
import { ApiError } from "./api";

export function ErrorNote({ error, retry }: { error: unknown; retry?: () => void }) {
  if (!error) return null;
  const fields = error instanceof ApiError ? error.fields : [];
  return (
    <div className="message error" role="alert">
      {error instanceof Error ? error.message : "Неизвестная ошибка"}
      {fields.length > 0 && (
        <ul>
          {fields.map((f) => (
            <li key={f.field + f.message}>{f.field}: {f.message}</li>
          ))}
        </ul>
      )}
      {retry && (
        <button type="button" className="button" onClick={retry}>Повторить</button>
      )}
    </div>
  );
}

export function Loading() {
  return <p className="muted" role="status">Загрузка…</p>;
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <label className="field">
      {label}
      {children}
    </label>
  );
}

export function values(event: FormEvent<HTMLFormElement>): Record<string, string> {
  event.preventDefault();
  return Object.fromEntries(new FormData(event.currentTarget)) as Record<string, string>;
}

export function Pager(props: {
  total: number; limit: number; offset: number; onChange: (offset: number) => void;
}) {
  const { total, limit, offset, onChange } = props;
  if (total <= limit) return null;
  return (
    <nav className="actions" aria-label="Страницы">
      <button type="button" className="button" disabled={offset === 0}
        onClick={() => onChange(Math.max(0, offset - limit))}>Назад</button>
      <span className="muted">{offset + 1}–{Math.min(offset + limit, total)} из {total}</span>
      <button type="button" className="button" disabled={offset + limit >= total}
        onClick={() => onChange(offset + limit)}>Дальше</button>
    </nav>
  );
}

export const formatDate = (value: string) => new Date(value).toLocaleString("ru-RU");
