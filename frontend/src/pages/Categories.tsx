import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { get, mutate, type Category, type Page } from "../api";
import { useUser } from "../session";
import { ErrorNote, Field, Loading, Pager, values } from "../ui";

export default function Categories() {
  const user = useUser();
  const queryClient = useQueryClient();
  const [offset, setOffset] = useState(0);
  const list = useQuery({
    queryKey: ["categories", user.id, "all", offset],
    queryFn: () => get<Page<Category>>(`/categories?include_inactive=true&limit=20&offset=${offset}`),
  });
  const action = useMutation({
    mutationFn: (run: () => Promise<unknown>) => run(),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["categories"] }),
  });

  return (
    <>
      <h1>Категории</h1>
      <form className="panel" onSubmit={(e) => {
        const form = e.currentTarget;
        const data = values(e);
        action.mutate(async () => { await mutate("POST", "/categories", data); form.reset(); });
      }}>
        <h2>Новая категория</h2>
        <Field label="Название"><input name="name" minLength={2} maxLength={80} required /></Field>
        <Field label="Описание"><input name="description" maxLength={500} /></Field>
        <button type="submit" className="button primary" disabled={action.isPending}>Создать</button>
      </form>
      <ErrorNote error={list.error ?? action.error} />
      {list.isPending && <Loading />}
      {list.data?.items.map((c) => (
        <form className="panel" key={`${c.id}-${c.name}-${c.description}`} onSubmit={(e) => {
          const data = values(e);
          action.mutate(() => mutate("PATCH", `/categories/${c.id}`, data));
        }}>
          <div className="fields-pair">
            <Field label="Название"><input name="name" defaultValue={c.name} minLength={2} maxLength={80} required /></Field>
            <Field label="Описание"><input name="description" defaultValue={c.description} maxLength={500} /></Field>
          </div>
          <div className="actions">
            <span className={c.active ? "pill good" : "pill"}>{c.active ? "Активна" : "Выключена"}</span>
            <button type="submit" className="button">Сохранить</button>
            <button type="button" className="button"
              onClick={() => action.mutate(() => mutate("PATCH", `/categories/${c.id}`, { active: !c.active }))}>
              {c.active ? "Выключить" : "Включить"}
            </button>
            <button type="button" className="button danger"
              onClick={() => window.confirm(`Удалить «${c.name}»?`) &&
                action.mutate(() => mutate("DELETE", `/categories/${c.id}`))}>Удалить</button>
          </div>
        </form>
      ))}
      {list.data && <Pager {...list.data} onChange={setOffset} />}
    </>
  );
}
