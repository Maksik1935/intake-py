import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { get, mutate, ROLE_NAMES, type Page, type User } from "../api";
import { useUser } from "../session";
import { ErrorNote, Loading, Pager } from "../ui";

export default function Users() {
  const user = useUser();
  const queryClient = useQueryClient();
  const [offset, setOffset] = useState(0);
  const list = useQuery({
    queryKey: ["users", user.id, offset],
    queryFn: () => get<Page<User>>(`/users?limit=20&offset=${offset}`),
  });
  const update = useMutation({
    mutationFn: ({ id, patch }: { id: string; patch: object }) => mutate("PATCH", `/users/${id}`, patch),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ["users"] }),
  });
  return (
    <>
      <h1>Пользователи</h1>
      <ErrorNote error={list.error ?? update.error} />
      {list.isPending && <Loading />}
      <ul className="list panel">
        {list.data?.items.map((u) => (
          <li key={u.id} className="between">
            <div>
              {u.email}
              <div className="muted small">{ROLE_NAMES[u.role]} · {u.active ? "активен" : "отключён"}</div>
            </div>
            {/* Себя и администраторов менять нельзя, кнопок для них нет. */}
            {u.role !== "ADMIN" && u.id !== user.id && (
              <div className="actions">
                <button type="button" className="button" disabled={update.isPending}
                  onClick={() => update.mutate({ id: u.id, patch: { role: u.role === "CLIENT" ? "REVIEWER" : "CLIENT" } })}>
                  Сделать {u.role === "CLIENT" ? "проверяющим" : "клиентом"}
                </button>
                <button type="button" className="button" disabled={update.isPending}
                  onClick={() => update.mutate({ id: u.id, patch: { active: !u.active } })}>
                  {u.active ? "Отключить" : "Включить"}
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
      {list.data && <Pager {...list.data} onChange={setOffset} />}
    </>
  );
}
