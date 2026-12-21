import { useMutation } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { forgetCsrf, mutate } from "../api";
import { useSession } from "../session";
import { ErrorNote, Field, values } from "../ui";

export function AuthPage({ mode }: { mode: "login" | "register" }) {
  const { signIn, notice } = useSession();
  const navigate = useNavigate();
  const register = mode === "register";

  const submit = useMutation({
    mutationFn: async (form: Record<string, string>) => {
      if (!register) return signIn(form.email, form.password);
      if (form.password !== form.confirm) throw new Error("Пароли не совпадают");
      forgetCsrf();
      await mutate("POST", "/auth/register", { email: form.email, password: form.password });
      await signIn(form.email, form.password);
      navigate("/requests");
    },
  });

  return (
    <section className="panel login-panel stack">
      <h1>{register ? "Регистрация" : "Вход"}</h1>
      {notice && <p className="message" role="status">{notice}</p>}
      <form onSubmit={(e) => submit.mutate(values(e))}>
        <Field label="Email">
          <input name="email" type="email" autoComplete="username" maxLength={254} required />
        </Field>
        <Field label="Пароль">
          <input name="password" type="password" minLength={12} maxLength={128} required
            autoComplete={register ? "new-password" : "current-password"} />
        </Field>
        {register && (
          <Field label="Повторите пароль">
            <input name="confirm" type="password" minLength={12} maxLength={128} required
              autoComplete="new-password" />
          </Field>
        )}
        <ErrorNote error={submit.error} />
        <button type="submit" className="button primary" disabled={submit.isPending}>
          {submit.isPending ? "Подождите…" : register ? "Зарегистрироваться" : "Войти"}
        </button>
      </form>
      <p>
        {register
          ? <Link to="/login">Уже есть учётная запись</Link>
          : <Link to="/register">Создать учётную запись</Link>}
      </p>
    </section>
  );
}
