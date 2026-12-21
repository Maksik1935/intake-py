import { useQueryClient } from "@tanstack/react-query";
import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Link, Navigate, NavLink, Route, Routes } from "react-router-dom";
import { ApiError, forgetCsrf, get, mutate, ROLE_NAMES, setSessionLostHandler, type User } from "./api";
import { AuthPage } from "./pages/Auth";
import { RequestList } from "./pages/RequestList";
import { SessionContext } from "./session";
import { ErrorNote, Loading } from "./ui";

const RequestForm = lazy(() => import("./pages/RequestForm"));
const RequestCard = lazy(() => import("./pages/RequestCard"));
const Categories = lazy(() => import("./pages/Categories"));
const Users = lazy(() => import("./pages/Users"));
const AuditLog = lazy(() => import("./pages/AuditLog"));

export function App() {
  const queryClient = useQueryClient();
  const [user, setUser] = useState<User | null>(null);
  const [ready, setReady] = useState(false);
  const [notice, setNotice] = useState("");
  const [failure, setFailure] = useState<unknown>(null);

  // Данные предыдущего пользователя не должны пережить смену сессии.
  const reset = useCallback((message: string) => {
    void queryClient.cancelQueries();
    queryClient.clear();
    forgetCsrf();
    setUser(null);
    setNotice(message);
  }, [queryClient]);

  const load = useCallback(async () => {
    setFailure(null);
    try {
      setUser(await get<User>("/auth/me"));
    } catch (error) {
      if (!(error instanceof ApiError && error.status === 401)) return setFailure(error);
    }
    setReady(true);
  }, []);

  useEffect(() => {
    setSessionLostHandler(() => reset("Сессия истекла. Войдите снова."));
    void load();
  }, [load, reset]);

  const signIn = async (email: string, password: string) => {
    const signedIn = await mutate<User>("POST", "/auth/login", { email, password });
    forgetCsrf(); // после входа сервер выдаёт новую сессию и токен
    queryClient.clear();
    setNotice("");
    setUser(signedIn);
  };

  const signOut = async () => {
    try {
      await mutate("POST", "/auth/logout");
      reset("");
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Не удалось выйти");
    }
  };

  if (failure) return <main className="shell shell-login"><ErrorNote error={failure} retry={load} /></main>;
  if (!ready) return <main className="shell shell-login"><Loading /></main>;

  return (
    <SessionContext.Provider value={{ user, notice, signIn, signOut }}>
      <header className="topbar">
        <div className="topbar-inner">
          <Link className="brand" to="/">
            <span className="brand-mark" aria-hidden="true">SI</span>Secure Intake
          </Link>
          {user && (
            <div className="account">
              <div>
                <div className="account-name">{user.email}</div>
                <div className="muted">{ROLE_NAMES[user.role]}</div>
              </div>
              <button type="button" className="button" onClick={signOut}>Выйти</button>
            </div>
          )}
        </div>
      </header>
      {!user ? (
        <main className="shell shell-login">
          <Routes>
            <Route path="/login" element={<AuthPage key="login" mode="login" />} />
            <Route path="/register" element={<AuthPage key="register" mode="register" />} />
            <Route path="*" element={<Navigate to="/login" replace />} />
          </Routes>
        </main>
      ) : (
        <main className="shell workspace">
          <nav className="workspace-nav" aria-label="Разделы">
            <NavLink className="button ghost" to="/requests">Заявки</NavLink>
            {user.role === "ADMIN" && (
              <>
                <NavLink className="button ghost" to="/admin/categories">Категории</NavLink>
                <NavLink className="button ghost" to="/admin/users">Пользователи</NavLink>
                <NavLink className="button ghost" to="/admin/audit">Аудит</NavLink>
              </>
            )}
          </nav>
          <div className="page">
            {notice && <p className="message error" role="alert">{notice}</p>}
            <Suspense fallback={<Loading />}>
              <Routes>
                <Route path="/requests" element={<RequestList />} />
                {user.role === "CLIENT" && <Route path="/requests/new" element={<RequestForm />} />}
                <Route path="/requests/:id" element={<RequestCard />} />
                {user.role === "ADMIN" && (
                  <>
                    <Route path="/admin/categories" element={<Categories />} />
                    <Route path="/admin/users" element={<Users />} />
                    <Route path="/admin/audit" element={<AuditLog />} />
                  </>
                )}
                <Route path="*" element={<Navigate to="/requests" replace />} />
              </Routes>
            </Suspense>
          </div>
        </main>
      )}
    </SessionContext.Provider>
  );
}
