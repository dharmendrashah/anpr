import { useMemo, useState, type FormEvent } from "react";
import { ClipboardCheck, Cpu, LayoutDashboard, LogOut, PackageCheck, RadioTower, ScanLine } from "lucide-react";
import { createApi } from "./api/client";
import { ApiContext } from "./ApiContext";
import { DeviceAlerts } from "./components/DeviceAlerts";
import { Toaster } from "@/components/ui/sonner";
import { Edge } from "./pages/Edge";
import { Overview } from "./pages/Overview";
import { Releases } from "./pages/Releases";
import { Review } from "./pages/Review";
import { Training } from "./pages/Training";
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
  SidebarMenuButton,
  SidebarMenuItem,
  SidebarProvider,
  SidebarTrigger,
  useSidebar,
} from "@/components/ui/sidebar";

const TOKEN_KEY = "anpr-hub-token";

const PAGES = {
  overview: { title: "Overview", icon: LayoutDashboard },
  review: { title: "Review", icon: ClipboardCheck },
  training: { title: "Training", icon: Cpu },
  releases: { title: "Releases", icon: PackageCheck },
  edge: { title: "Gates", icon: RadioTower },
} as const;
type Page = keyof typeof PAGES;

function Brand() {
  return (
    <div className="flex items-center gap-2 px-2 py-1.5">
      <div className="flex size-8 items-center justify-center rounded-md bg-primary text-primary-foreground">
        <ScanLine className="size-4" />
      </div>
      <div className="grid text-left leading-tight">
        <span className="text-sm font-semibold">ANPR Hub</span>
        <span className="text-xs text-muted-foreground">Training and review</span>
      </div>
    </div>
  );
}

function Menu({ page, onPage }: { page: Page; onPage: (page: Page) => void }) {
  const { isMobile, setOpenMobile } = useSidebar();
  return (
    <Sidebar>
      <SidebarHeader>
        <Brand />
      </SidebarHeader>
      <SidebarContent>
        <SidebarGroup>
          <SidebarGroupLabel>Workspace</SidebarGroupLabel>
          <SidebarGroupContent>
            <SidebarMenu>
              {(Object.keys(PAGES) as Page[]).map((key) => {
                const Icon = PAGES[key].icon;
                return (
                  <SidebarMenuItem key={key}>
                    <SidebarMenuButton
                      isActive={page === key}
                      aria-current={page === key ? "page" : undefined}
                      onClick={() => {
                        onPage(key);
                        if (isMobile) setOpenMobile(false);
                      }}
                    >
                      <Icon />
                      <span>{PAGES[key].title}</span>
                    </SidebarMenuButton>
                  </SidebarMenuItem>
                );
              })}
            </SidebarMenu>
          </SidebarGroupContent>
        </SidebarGroup>
      </SidebarContent>
      <SidebarFooter>
        <p className="px-2 pb-1 text-xs text-muted-foreground">Plate and truck-front detectors</p>
      </SidebarFooter>
    </Sidebar>
  );
}

export function App() {
  const [token, setToken] = useState(() => sessionStorage.getItem(TOKEN_KEY) ?? "");
  const [page, setPage] = useState<Page>("overview");
  const api = useMemo(() => createApi(() => token), [token]);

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
        <Menu page={page} onPage={setPage} />
        <SidebarInset>
          <header className="sticky top-0 z-10 flex h-14 items-center gap-2 border-b bg-background/95 px-4 backdrop-blur">
            <SidebarTrigger className="-ml-1" />
            <h1 className="text-sm font-medium">{PAGES[page].title}</h1>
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
            {page === "overview" && <Overview onGoToReview={() => setPage("review")} />}
            {page === "review" && <Review />}
            {page === "training" && <Training />}
            {page === "releases" && <Releases />}
            {page === "edge" && <Edge />}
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
