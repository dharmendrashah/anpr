import type { ImageView } from "../api/types.gen";
import { Badge } from "@/components/ui/badge";
import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import { boxSummary, hidesPlate } from "../lib/review";
import { clock } from "../lib/time";
import { BoxOverlay } from "./BoxOverlay";

function plateText(image: ImageView, queue: string): string {
  if (hidesPlate(image, queue)) return "hidden";
  if (image.plate_unreadable) return "unreadable";
  return image.plate_text ?? "–";
}

/** The images of one page. A row opens the image in the popup; Tab reaches a row, Enter opens it. */
export function ReviewTable({
  images,
  queue,
  onOpen,
}: {
  images: readonly ImageView[];
  queue: string;
  onOpen: (id: string) => void;
}) {
  return (
    <Table>
      <TableHeader>
        <TableRow>
          <TableHead>Picture</TableHead>
          <TableHead className="hidden sm:table-cell">Time</TableHead>
          <TableHead className="hidden md:table-cell">Gate</TableHead>
          <TableHead>Status</TableHead>
          <TableHead>Plate</TableHead>
          <TableHead className="hidden md:table-cell">Flags</TableHead>
          <TableHead className="hidden lg:table-cell">Boxes</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {images.map((image) => {
          const when = image.reviewed_at ?? image.captured_at;
          return (
            <TableRow
              key={image.id}
              tabIndex={0}
              data-testid="image-row"
              aria-label={`Open ${image.id}`}
              className="cursor-pointer"
              onClick={() => onOpen(image.id)}
              onKeyDown={(event) => {
                if (event.key === "Enter" && event.target === event.currentTarget) onOpen(image.id);
              }}
            >
              <TableCell>
                <BoxOverlay image={image} />
              </TableCell>
              <TableCell className="hidden whitespace-nowrap sm:table-cell">{when ? clock(when) : "–"}</TableCell>
              <TableCell className="hidden md:table-cell">{image.device}</TableCell>
              <TableCell>{image.status.replace("_", " ")}</TableCell>
              <TableCell className="font-mono">{plateText(image, queue)}</TableCell>
              <TableCell className="hidden md:table-cell">
                <span className="flex flex-wrap gap-1">
                  {image.golden && <Badge>golden</Badge>}
                  {image.exam && <Badge variant="secondary">exam</Badge>}
                  {image.audit_pending && <Badge variant="outline">audit</Badge>}
                </span>
              </TableCell>
              <TableCell className="hidden lg:table-cell">{boxSummary(image)}</TableCell>
            </TableRow>
          );
        })}
      </TableBody>
    </Table>
  );
}
