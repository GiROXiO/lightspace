import { ExternalLink } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import type { VistaPreviaEnlace as DatosVistaPrevia } from "@/types/api";
import { tieneVistaPrevia } from "@/lib/enlaces";

interface Props {
  url: string;
  compacta?: boolean;
}

function dominio(url: string) {
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return url;
  }
}

export function VistaPreviaEnlace({ url, compacta = false }: Props) {
  const consulta = useQuery({
    queryKey: ["vista-previa-enlace", url],
    queryFn: () =>
      api<DatosVistaPrevia>("GET", "/archivos/preview", {
        consulta: { url },
      }),
    staleTime: 60 * 60 * 1000,
    gcTime: 4 * 60 * 60 * 1000,
    retry: false,
    // Para los demás sitios no se pregunta: la tarjeta muestra la dirección
    enabled: tieneVistaPrevia(url),
  });
  const datos = consulta.data;

  return (
    <a
      href={url}
      target="_blank"
      rel="noopener noreferrer nofollow"
      referrerPolicy="no-referrer"
      aria-label={`Abrir enlace: ${datos?.titulo ?? dominio(url)}`}
      className={`group block overflow-hidden rounded-lg border bg-card transition-colors hover:bg-muted/40 ${compacta ? "max-w-xl" : "max-w-2xl"}`}
    >
      {datos?.imagen && (
        <img
          src={datos.imagen}
          alt={
            datos.titulo
              ? `Vista previa: ${datos.titulo}`
              : "Vista previa del enlace"
          }
          loading="lazy"
          referrerPolicy="no-referrer"
          className={`w-full bg-muted object-cover ${compacta ? "max-h-40" : "max-h-72"}`}
        />
      )}
      <div className="space-y-1 p-3">
        <p className="flex items-center gap-1 text-xs text-muted-foreground">
          <span className="truncate">{datos?.sitio ?? dominio(url)}</span>
          <ExternalLink className="size-3 shrink-0" aria-hidden="true" />
        </p>
        <p className="line-clamp-2 text-sm font-semibold break-all group-hover:underline">
          {datos?.titulo ?? url}
        </p>
        {datos?.descripcion && !compacta && (
          <p className="line-clamp-3 text-sm text-muted-foreground">
            {datos.descripcion}
          </p>
        )}
      </div>
    </a>
  );
}
