import { useEffect, useMemo, useState, type FormEvent } from "react";
import { LogOut, ScanLine } from "lucide-react";
import { Link, Navigate, Route, Routes, useLocation } from "react-router";
import { createApi } from "./api/client";
import { ApiContext, useApi } from "./ApiContext";
import { DeviceAlerts } from "./components/DeviceAlerts";
import { ROUTES, isActive, titleFor } from "./routes";
import { Toaster } from "@/components/ui/sonner";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import {
  Sidebar,
  SidebarContent,
  SidebarFooter,
  SidebarGroup,
  SidebarGroupContent,
  SidebarGroupLabel,
  SidebarHeader,
  SidebarInset,
  SidebarMenu,
  SidebarMenuBadge,
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar";

const TOKEN_KEY = "anpr-hub-token";
const NAV = ROUTES.flatMap((route) => (route.nav ? [route.nav] : []));
const GROUPS = ["Work", "Models"] as const;

function Brand() {
  return (
    <div className="flex items-center gap-2 px-2 py-1.5">
      <div className="flex size-8 items-center justify-center rounded-md bg-primary text-primary-foreground">
        <ScanLine className="size-4" />
      </div>
      <div className="grid text-left leading-tight">
        <span className="text-sm font-semibold">ANPR Hub</span>
        <span className="text-xs text-muted-foreground">Gates, review and training</span>
      </div>
    </div>
  );
}

/** How many chosen models the gates do not run yet; looked at again whenever the page changes. */
function useModelsToRelease(pathname: string): number {
  const api = useApi();
  const [count, setCount] = useState(0);
  useEffect(() => {
    let live = true;
    const load = () => {
      api.modelTypes().then(
        (page) => live && setCount(page.items.filter((type) => type.chosen_not_released).length),
        () => undefined,
      );
    };
    load();
    const timer = setInterval(load, 60000);
    return () => {
      live = false;
      clearInterval(timer);
    };
  }, [api, pathname]);
  return count;
}

function Menu() {
  const { isMobile, setOpenMobile } = useSidebar();
  const { pathname } = useLocation();
  const toRelease = useModelsToRelease(pathname);
  return (
    <Sidebar>
      <SidebarHeader>
        <Brand />
      </SidebarHeader>
      <SidebarContent>
        {GROUPS.map((group) => (
          <SidebarGroup key={group}>
            <SidebarGroupLabel>{group}</SidebarGroupLabel>
            <SidebarGroupContent>
              <SidebarMenu>
                {NAV.filter((item) => item.group === group).map((item) => (
                  <SidebarMenuItem key={item.to}>
                    <SidebarMenuButton asChild isActive={isActive(item.to, pathname)}>
                      <Link to={item.to} aria-current={isActive(item.to, pathname) ? "page" : undefined} onClick={() => isMobile && setOpenMobile(false)}>
                        <item.icon />
                        <span>{item.label}</span>
                      </Link>
                    </SidebarMenuButton>
                    {item.to === "/releases" && toRelease > 0 && (
                      <SidebarMenuBadge aria-label={`${toRelease} chosen but not released`}>{toRelease}</SidebarMenuBadge>
                    )}
                  </SidebarMenuItem>
                ))}
              </SidebarMenu>
            </SidebarGroupContent>
          </SidebarGroup>
        ))}
      </SidebarContent>
      <SidebarFooter>
        <p className="px-2 pb-1 text-xs text-muted-foreground">Plate and truck-front detectors</p>
      </SidebarFooter>
    </Sidebar>
  );
}

function NotFound() {
  return (
    <p className="text-sm text-muted-foreground">
      There is no page here. <Link to="/overview" className="underline">Go to the overview</Link>
    </p>
  );
}

export function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem(TOKEN_KEY) ?? "");
  const api = useMemo(() => createApi(() => token), [token]);
  const { pathname } = useLocation();

  if (!token) {
    return (
      <Login
        onToken={(value) => {
          sessionStorage.setItem(TOKEN_KEY, value);
          setToken(value);
        }}
      />
    );
  }

  return (
    <ApiContext.Provider value={api}>
      <DeviceAlerts />
      <Toaster position="top-right" />
      <SidebarProvider>
        <Menu />
        <SidebarInset>
          <header className="sticky top-0 z-10 flex h-14 items-center gap-2 border-b bg-background/95 px-4 backdrop-blur">
            <SidebarTrigger className="-ml-1" />
            <h1 className="text-sm font-medium">{titleFor(pathname)}</h1>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              className="ml-auto"
              onClick={() => {
                sessionStorage.removeItem(TOKEN_KEY);
                setToken("");
              }}
            >
              <LogOut />
              <span>Sign out</span>
            </Button>
          </header>
          <main className="mx-auto w-full max-w-screen-2xl flex-1 p-4 md:p-6">
            <Routes>
              <Route path="/" element={<Navigate to="/overview" replace />} />
              {ROUTES.map((route) => (
                <Route key={route.path} path={route.path} element={route.element} />
              ))}
              <Route path="*" element={<NotFound />} />
            </Routes>
          </main>
        </SidebarInset>
      </SidebarProvider>
    </ApiContext.Provider>
  );
}

function Login({ onToken }: { onToken: (token: string) => void }) {
  const [value, setValue] = useState("");
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (value.trim()) onToken(value.trim());
  };
  return (
    <div className="flex min-h-svh items-center justify-center bg-muted/40 p-4">
      <Card className="w-full max-w-sm">
        <CardHeader>
          <div className="mb-2 flex size-10 items-center justify-center rounded-md bg-primary text-primary-foreground">
            <ScanLine className="size-5" />
          </div>
          <CardTitle>ANPR Hub</CardTitle>
          <CardDescription>Sign in with your access token to review images and train models.</CardDescription>
        </CardHeader>
        <CardContent>
          <form onSubmit={submit} className="space-y-4">
            <div className="space-y-2">
              <Label htmlFor="token">Access token</Label>
              <Input id="token" type="password" autoFocus autoComplete="off" value={value} onChange={(e) => setValue(e.target.value)} />
            </div>
            <Button type="submit" className="w-full">
              Sign in
            </Button>
          </form>
        </CardContent>
      </Card>
    </div>
  );
}
