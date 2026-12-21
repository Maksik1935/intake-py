import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { get, type Audit, type Page } from "../api";
import { useUser } from "../session";
import { ErrorNote, Field, formatDate, Loading, Pager, values } from "../ui";

export default function AuditLog() {
  const user = useUser();
  const [target, setTarget] = useState("");
  const [offset, setOffset] = useState(0);
  const list = useQuery({
    queryKey: ["audit", user.id, target, offset],
    queryFn: () =>
      get<Page<Audit>>(`/audit-events?limit=50&offset=${offset}${target ? `&target_id=${encodeURIComponent(target)}` : ""}`),
  });
  return (
    <>
      <h1>Аудит</h1>
      <form onSubmit={(e) => { setTarget(values(e).target.trim()); setOffset(0); }}>
        <Field label="Идентификатор объекта"><input name="target" /></Field>
        <button type="submit" className="button">Найти</button>
      </form>
      <ErrorNote error={list.error} />
      {list.isPending && <Loading />}
      {list.data?.total === 0 && <p className="empty">Событий нет.</p>}
      <ul className="list panel">
        {list.data?.items.map((event) => (
          <li key={event.id}>
            <strong>{event.action}</strong> · {formatDate(event.created_at)}
            <div className="identifier">объект {event.target_id} · автор {event.actor_id ?? "система"}</div>
          </li>
        ))}
      </ul>
      {list.data && <Pager {...list.data} onChange={setOffset} />}
    </>
  );
}
