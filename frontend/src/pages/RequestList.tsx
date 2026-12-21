import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Link } from "react-router-dom";
import { get, STATUS_NAMES, type Category, type IntakeRequest, type Page, type Status } from "../api";
import { useUser } from "../session";
import { ErrorNote, formatDate, Loading, Pager } from "../ui";

const LIMIT = 20;

export function RequestList() {
  const user = useUser();
  const [status, setStatus] = useState("");
  const [category, setCategory] = useState("");
  const [offset, setOffset] = useState(0);

  const query = new URLSearchParams({ limit: String(LIMIT), offset: String(offset) });
  if (status) query.set("status", status);
  if (category) query.set("category_id", category);

  const list = useQuery({
    queryKey: ["requests", user.id, query.toString()],
    queryFn: () => get<Page<IntakeRequest>>(`/requests?${query}`),
  });
  const counts = useQuery({
    queryKey: ["dashboard", user.id],
    queryFn: () => get<Record<Status, number>>("/dashboard"),
  });
  const categories = useQuery({
    queryKey: ["categories", user.id],
    queryFn: () => get<Page<Category>>("/categories?limit=100"),
  });

  const filtered = Boolean(status || category);
  const choose = (set: (value: string) => void) => (value: string) => {
    set(value);
    setOffset(0);
  };

  return (
    <>
      <div className="page-header">
        <h1>Заявки</h1>
        {user.role === "CLIENT" && <Link className="button primary" to="/requests/new">Новая заявка</Link>}
      </div>
      <div className="actions" aria-label="Счётчики">
        {Object.entries(STATUS_NAMES).map(([key, name]) => (
          <span className="pill" key={key}>{name}: {counts.data?.[key as Status] ?? "…"}</span>
        ))}
      </div>
      <div className="fields-pair">
        <label className="field">Статус
          <select value={status} onChange={(e) => choose(setStatus)(e.target.value)}>
            <option value="">Все</option>
            {Object.entries(STATUS_NAMES).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
          </select>
        </label>
        <label className="field">Категория
          <select value={category} onChange={(e) => choose(setCategory)(e.target.value)}>
            <option value="">Все</option>
            {categories.data?.items.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
          </select>
        </label>
      </div>
      <ErrorNote error={list.error} retry={() => void list.refetch()} />
      {list.isPending && <Loading />}
      {list.data && list.data.items.length === 0 && (
        <p className="empty">{filtered ? "По фильтру ничего не найдено." : "Заявок пока нет."}</p>
      )}
      {list.data && list.data.items.length > 0 && (
        <ul className="list panel">
          {list.data.items.map((item) => (
            <li key={item.id} className="between">
              <div>
                <Link to={`/requests/${item.id}`}>{item.title}</Link>
                <div className="muted small">{item.category_name} · {formatDate(item.updated_at)}</div>
              </div>
              <span className="pill">{STATUS_NAMES[item.status]}</span>
            </li>
          ))}
        </ul>
      )}
      {list.data && <Pager {...list.data} onChange={setOffset} />}
    </>
  );
}
