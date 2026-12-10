import { useState, type FormEvent } from "react";
import type { DeviceView } from "../api/types.gen";
import { useApi } from "../ApiContext";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Table, TableBody, TableCell, TableRow } from "@/components/ui/table";

const zoneNames = (): string[] => {
  const known = (Intl as { supportedValuesOf?: (key: string) => string[] }).supportedValuesOf;
  return known ? known("timeZone") : [];
};

const text = (value: number | null | undefined) => (value === null || value === undefined ? "" : String(value));

export function SiteSettings({ device, onChanged }: { device: DeviceView; onChanged: () => void }) {
  const api = useApi();
  const [zone, setZone] = useState(device.site?.timezone ?? "");
  const [latitude, setLatitude] = useState(text(device.site?.latitude));
  const [longitude, setLongitude] = useState(text(device.site?.longitude));
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  const save = async (event: FormEvent) => {
    event.preventDefault();
    setError(null);
    setSaved(false);
    const place = latitude.trim() !== "" || longitude.trim() !== "";
    try {
      await api.updateDevice(device.id, {
        site: {
          timezone: zone.trim(),
          latitude: place ? Number(latitude) : null,
          longitude: place ? Number(longitude) : null,
        },
      });
      setSaved(true);
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  };

  const today = device.site_today;
  return (
    <form onSubmit={(event) => void save(event)} className="space-y-2">
      <h3 className="text-sm font-medium">Time zone and place</h3>
      <p className="text-xs text-muted-foreground">Camera schedules follow this zone, and sunrise and sunset follow the place.</p>
      {error && (
        <Alert variant="destructive">
          <AlertDescription>{error}</AlertDescription>
        </Alert>
      )}
      {saved && (
        <Alert role="status">
          <AlertDescription>Saved.</AlertDescription>
        </Alert>
      )}
      <div className="overflow-hidden rounded-md border">
        <Table>
          <TableBody>
            <TableRow>
              <TableCell className="w-48 text-muted-foreground">Time zone</TableCell>
              <TableCell>
                <Input aria-label="Time zone" list="zone-names" value={zone} onChange={(e) => setZone(e.target.value)} placeholder="Asia/Muscat" />
                <datalist id="zone-names">
                  {zoneNames().map((name) => (
                    <option key={name} value={name} />
                  ))}
                </datalist>
              </TableCell>
            </TableRow>
            <TableRow>
              <TableCell className="text-muted-foreground">Latitude</TableCell>
              <TableCell>
                <Input aria-label="Latitude" inputMode="decimal" value={latitude} onChange={(e) => setLatitude(e.target.value)} placeholder="24.35" />
              </TableCell>
            </TableRow>
            <TableRow>
              <TableCell className="text-muted-foreground">Longitude</TableCell>
              <TableCell>
                <Input aria-label="Longitude" inputMode="decimal" value={longitude} onChange={(e) => setLongitude(e.target.value)} placeholder="56.71" />
              </TableCell>
            </TableRow>
            {today && (
              <TableRow>
                <TableCell className="text-muted-foreground">Today</TableCell>
                <TableCell>
                  {today.sunrise && today.sunset ? `Sunrise ${today.sunrise}, sunset ${today.sunset}, ` : "No sunrise or sunset times (set the place), "}
                  gate time now {today.now}
                </TableCell>
              </TableRow>
            )}
          </TableBody>
        </Table>
      </div>
      <Button type="submit" variant="outline" disabled={zone.trim() === ""}>
        Save time zone and place
      </Button>
    </form>
  );
}
