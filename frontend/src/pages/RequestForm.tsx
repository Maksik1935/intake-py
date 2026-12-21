import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { get, mutate, type Category, type IntakeRequest, type Page } from "../api";
import { useUser } from "../session";
import { ErrorNote, Field, Loading, values } from "../ui";

/** Поля заявки, общие для создания и редактирования. */
export function RequestFields({ item }: { item?: IntakeRequest }) {
  const user = useUser();
  const categories = useQuery({
    queryKey: ["categories", user.id],
    queryFn: () => get<Page<Category>>("/categories?limit=100"),
  });
  if (categories.isPending) return <Loading />;
  const options = categories.data?.items ?? [];
  // Текущая категория могла быть выключена, но её имя нужно сохранить.
  const retired = item && !options.some((c) => c.id === item.category_id);
  return (
    <>
      <ErrorNote error={categories.error} retry={() => void categories.refetch()} />
      {options.length === 0 && !item && (
        <p className="message">Категорий пока нет. Их должен добавить администратор.</p>
      )}
      <Field label="Категория">
        <select name="category_id" defaultValue={item?.category_id} required>
          {retired && <option value={item.category_id}>{item.category_name} (выключена)</option>}
          {options.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
        </select>
      </Field>
      <Field label="Тема">
        <input name="title" defaultValue={item?.title} minLength={3} maxLength={120} required />
      </Field>
      <Field label="Описание">
        <textarea name="description" rows={8} maxLength={5000} defaultValue={item?.description} />
      </Field>
    </>
  );
}

export default function RequestForm() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const create = useMutation({
    mutationFn: (form: Record<string, string>) => mutate<IntakeRequest>("POST", "/requests", form),
    onSuccess: async (item) => {
      await queryClient.invalidateQueries();
      navigate(`/requests/${item.id}`);
    },
  });
  return (
    <section className="panel narrow stack">
      <h1>Новая заявка</h1>
      <form onSubmit={(e) => create.mutate(values(e))}>
        <RequestFields />
        <ErrorNote error={create.error} />
        <button type="submit" className="button primary" disabled={create.isPending}>Сохранить черновик</button>
      </form>
    </section>
  );
}
