import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import {
  download, get, mutate, STATUS_NAMES,
  type Attachment, type Comment, type IntakeRequest, type Page, type User,
} from "../api";
import { useUser } from "../session";
import { ErrorNote, Field, formatDate, Loading, Pager, values } from "../ui";
import { RequestFields } from "./RequestForm";

/** Мутация, после которой (в том числе при 409) перечитываем состояние. */
function useAction<T>(run: (input: T) => Promise<unknown>) {
  const queryClient = useQueryClient();
  return useMutation({ mutationFn: run, onSettled: () => queryClient.invalidateQueries() });
}

export default function RequestCard() {
  const { id } = useParams();
  const user = useUser();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const item = useQuery({
    queryKey: ["request", user.id, id],
    queryFn: () => get<IntakeRequest>(`/requests/${id}`),
  });
  const action = useAction((run: () => Promise<unknown>) => run());
  const remove = useMutation({
    mutationFn: () => mutate("DELETE", `/requests/${id}`),
    onSuccess: () => {
      queryClient.removeQueries({ queryKey: ["request", user.id, id] });
      void queryClient.invalidateQueries();
      navigate("/requests");
    },
  });

  if (item.isPending) return <Loading />;
  if (!item.data) return <ErrorNote error={item.error} retry={() => void item.refetch()} />;
  const data = item.data;
  const owner = user.role === "CLIENT";
  const editable = owner && (data.status === "DRAFT" || data.status === "CHANGES_REQUESTED");
  const final = data.status === "COMPLETED" || data.status === "REJECTED";
  const command = (name: string, body?: unknown) =>
    action.mutate(() => mutate("POST", `/requests/${id}/${name}`, body));

  return (
    <>
      <div className="page-header">
        <h1>{data.title}</h1>
        <span className="pill">{STATUS_NAMES[data.status]}</span>
      </div>
      <p className="muted small">{data.category_name} · изменена {formatDate(data.updated_at)}</p>
      <ErrorNote error={action.error ?? remove.error} />

      {editable ? (
        <section className="panel stack">
          {/* key намеренно по id: после 409 введённый текст сохраняется. */}
          <form key={data.id} onSubmit={(e) => {
            const form = values(e);
            if (!form.category_id) return; // справочник ещё загружается
            const { submitter } = e.nativeEvent as SubmitEvent;
            if (submitter?.getAttribute("value") === "submit") {
              command("submit", form);
            } else {
              action.mutate(() => mutate("PATCH", `/requests/${id}`, form));
            }
          }}>
            <RequestFields item={data} />
            <div className="actions">
              <button type="submit" className="button" disabled={action.isPending || remove.isPending}>Сохранить</button>
              <button type="submit" value="submit" className="button primary"
                disabled={action.isPending || remove.isPending}>Отправить</button>
              {data.status === "DRAFT" && (
                <button type="button" className="button danger" disabled={action.isPending || remove.isPending}
                  onClick={() => window.confirm("Удалить черновик?") && remove.mutate()}>Удалить</button>
              )}
            </div>
          </form>
        </section>
      ) : (
        <section className="panel">
          <dl className="facts"><div><dt>Описание</dt><dd>{data.description}</dd></div></dl>
        </section>
      )}

      {user.role === "ADMIN" && ["SUBMITTED", "IN_REVIEW", "CHANGES_REQUESTED"].includes(data.status) && (
        <Assign current={data.reviewer_id} onAssign={(reviewer_id) => command("assign", { reviewer_id })} />
      )}

      {user.role === "REVIEWER" && data.status === "SUBMITTED" && (
        <button type="button" className="button primary" disabled={action.isPending}
          onClick={() => command("start-review")}>Начать рассмотрение</button>
      )}
      {user.role === "REVIEWER" && data.status === "IN_REVIEW" && (
        <form className="panel" onSubmit={(e) => {
          e.preventDefault();
          const { submitter } = e.nativeEvent as SubmitEvent;
          const { reason } = values(e);
          command((submitter as HTMLButtonElement).value, { reason });
        }}>
          <Field label="Причина (увидит клиент)">
            <textarea name="reason" rows={3} maxLength={2000} required />
          </Field>
          <div className="actions">
            <button type="submit" className="button" value="request-changes">Вернуть на уточнение</button>
            <button type="submit" className="button danger" value="reject">Отклонить</button>
            <button type="button" className="button primary" onClick={() => command("complete")}>Завершить</button>
          </div>
        </form>
      )}

      <Comments id={data.id}
        canWrite={user.role !== "ADMIN" && data.status !== "DRAFT" && !final} />
      {user.role !== "ADMIN" && <Files id={data.id} canEdit={editable} />}
    </>
  );
}

function Assign(props: { current: string | null; onAssign: (id: string) => void }) {
  const user = useUser();
  const reviewers = useQuery({
    queryKey: ["users", user.id, "reviewers"],
    queryFn: () => get<Page<User>>("/users?role=REVIEWER&active=true&limit=100"),
  });
  if (reviewers.isPending) return <Loading />;
  return (
    <form className="panel" onSubmit={(e) => props.onAssign(values(e).reviewer_id)}>
      <ErrorNote error={reviewers.error} />
      <Field label="Проверяющий">
        <select name="reviewer_id" key={props.current} defaultValue={props.current ?? ""} required>
          <option value="" disabled>Выберите</option>
          {reviewers.data?.items.map((r) => <option key={r.id} value={r.id}>{r.email}</option>)}
        </select>
      </Field>
      <button type="submit" className="button primary">{props.current ? "Переназначить" : "Назначить"}</button>
    </form>
  );
}

function Comments({ id, canWrite }: { id: string; canWrite: boolean }) {
  const user = useUser();
  const [offset, setOffset] = useState(0);
  const list = useQuery({
    queryKey: ["comments", user.id, id, offset],
    queryFn: () => get<Page<Comment>>(`/requests/${id}/comments?limit=20&offset=${offset}`),
  });
  const add = useAction(async (form: HTMLFormElement) => {
    const data = new FormData(form);
    await mutate("POST", `/requests/${id}/comments`, {
      body: data.get("body"),
      internal: data.get("internal") === "on",
    });
    form.reset();
  });
  return (
    <section className="panel stack" aria-labelledby="comments">
      <h2 id="comments">Переписка</h2>
      <ErrorNote error={list.error ?? add.error} />
      {list.data?.total === 0 && <p className="empty">Сообщений нет.</p>}
      <ul className="list">
        {list.data?.items.map((c) => (
          <li key={c.id}>
            <span className="muted small">
              {c.author_id === user.id ? "Вы" : "Собеседник"} · {formatDate(c.created_at)}
            </span>
            {c.internal && <span className="pill">Служебная заметка</span>}
            <p className="comment">{c.body}</p>
          </li>
        ))}
      </ul>
      {list.data && <Pager {...list.data} onChange={setOffset} />}
      {canWrite && (
        <form onSubmit={(e) => { e.preventDefault(); add.mutate(e.currentTarget); }}>
          <Field label="Сообщение">
            <textarea name="body" rows={3} maxLength={2000} required />
          </Field>
          {user.role === "REVIEWER" && (
            <label><input type="checkbox" name="internal" style={{ width: "auto", minHeight: 0 }} /> Служебная заметка</label>
          )}
          <button type="submit" className="button" disabled={add.isPending}>Отправить сообщение</button>
        </form>
      )}
    </section>
  );
}

function Files({ id, canEdit }: { id: string; canEdit: boolean }) {
  const user = useUser();
  const base = `/requests/${id}/attachments`;
  const list = useQuery({
    queryKey: ["attachments", user.id, id],
    queryFn: () => get<Attachment[]>(base),
  });
  const action = useAction((run: () => Promise<unknown>) => run());
  return (
    <section className="panel stack" aria-labelledby="files">
      <h2 id="files">Документы</h2>
      <ErrorNote error={list.error ?? action.error} />
      {list.data?.length === 0 && <p className="empty">Файлов нет.</p>}
      <ul className="list">
        {list.data?.map((file) => (
          <li key={file.id} className="between">
            <span>{file.filename} · {Math.ceil(file.size / 1024)} КБ</span>
            <span className="actions">
              <button type="button" className="button"
                onClick={() => action.mutate(() => download(`${base}/${file.id}`, file.filename))}>Скачать</button>
              {canEdit && (
                <button type="button" className="button danger"
                  onClick={() => action.mutate(() => mutate("DELETE", `${base}/${file.id}`))}>Удалить</button>
              )}
            </span>
          </li>
        ))}
      </ul>
      {canEdit && (
        <form onSubmit={(e) => {
          e.preventDefault();
          const form = e.currentTarget;
          const data = new FormData(form);
          action.mutate(async () => { await mutate("POST", base, data); form.reset(); });
        }}>
          <Field label="PDF, PNG или JPEG до 5 МБ">
            <input type="file" name="file" accept=".pdf,.png,.jpg,.jpeg" required />
          </Field>
          <button type="submit" className="button" disabled={action.isPending}>Загрузить</button>
        </form>
      )}
    </section>
  );
}
