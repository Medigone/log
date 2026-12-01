import { useState } from "react";
import { LoaderCircle } from "lucide-react";
import { toast } from "sonner";
import { Button } from "@/components/ui/button";
import { Dialog, DialogBody, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from "@/components/ui/dialog";
import { Field, FieldDescription, FieldGroup, FieldLabel } from "@/components/ui/field";
import { Input } from "@/components/ui/input";
import { apiErrorMessage } from "@/shared/api/distribution";
import {
  useAnalyticsSettings,
  useSaveAnalyticsSettings,
  type AnalyticsSettingKey,
  type AnalyticsSettings,
} from "@/shared/api/analytics";

const GROUPS: Array<{ title: string; description?: string; keys: AnalyticsSettingKey[] }> = [
  {
    title: "Alertes de stock",
    description: "Appliquées à la situation actuelle du stock.",
    keys: ["seuil_stock_dormant_jours", "seuil_couverture_faible_jours", "seuil_surstock_jours", "delai_reappro_defaut_jours"],
  },
  { title: "Remises", keys: ["seuil_remise_commerciale"] },
  {
    title: "Fiabilité des coûts",
    description: "Part du CA livré dont le coût est estimé au coût actuel. Sans coût de substitution, la fiabilité est toujours insuffisante.",
    keys: ["seuil_fiabilite_elevee", "seuil_fiabilite_insuffisante"],
  },
  {
    title: "Priorisation",
    description: "Délai avant qu’un risque (rupture, péremption) se matérialise.",
    keys: ["horizon_urgent_jours", "horizon_prioritaire_jours"],
  },
];

/** Paramètres du module Analyses (`Parametres Analyses`) : réservé aux responsables, comme la page. */
export function AnalyticsSettingsDialog({ onClose, onSaved }: { onClose: () => void; onSaved: () => void }) {
  const { data, error, isLoading, mutate } = useAnalyticsSettings();
  const settings = data?.message;
  return (
    <Dialog open onOpenChange={(open) => !open && onClose()}>
      <DialogContent size="sm:max-w-2xl">
        <DialogHeader>
          <DialogTitle>Paramètres des analyses</DialogTitle>
          <DialogDescription>Seuils des alertes, de la fiabilité des coûts et de la priorisation.</DialogDescription>
        </DialogHeader>
        {error ? (
          <p role="alert" className="text-sm text-red-700">{apiErrorMessage(error)}</p>
        ) : isLoading || !settings ? (
          <div className="grid min-h-40 place-items-center">
            <LoaderCircle className="size-5 animate-spin text-muted-foreground" />
          </div>
        ) : (
          <SettingsForm
            settings={settings}
            onCancel={onClose}
            onSaved={(next) => {
              void mutate({ message: next }, { revalidate: false });
              onSaved();
              onClose();
            }}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function SettingsForm({
  settings,
  onCancel,
  onSaved,
}: {
  settings: AnalyticsSettings;
  onCancel: () => void;
  onSaved: (next: AnalyticsSettings) => void;
}) {
  const [values, setValues] = useState(() =>
    Object.fromEntries(Object.entries(settings.values).map(([key, value]) => [key, String(value)])) as Record<AnalyticsSettingKey, string>,
  );
  const { save, loading } = useSaveAnalyticsSettings();

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    try {
      const payload = Object.fromEntries(Object.entries(values).map(([key, value]) => [key, Number(value.replace(",", "."))]));
      const next = await save(payload);
      toast.success("Paramètres enregistrés");
      onSaved(next);
    } catch (error) {
      toast.error(apiErrorMessage(error));
    }
  };

  return (
    <form onSubmit={submit} className="flex min-h-0 flex-1 flex-col gap-4">
      <DialogBody className="flex flex-col gap-5">
        {GROUPS.map((group) => (
          <FieldGroup key={group.title} className="gap-3">
            <div>
              <h3 className="text-sm font-semibold">{group.title}</h3>
              {group.description && <p className="t-meta text-muted-foreground">{group.description}</p>}
            </div>
            <div className="grid gap-3 sm:grid-cols-2">
              {group.keys.map((key) => (
                <Field key={key}>
                  <FieldLabel htmlFor={`analytics-${key}`}>{settings.labels[key]}</FieldLabel>
                  <Input
                    id={`analytics-${key}`}
                    inputMode="decimal"
                    value={values[key]}
                    onChange={(event) => setValues((current) => ({ ...current, [key]: event.target.value }))}
                  />
                  <FieldDescription>Par défaut : {settings.defaults[key]}</FieldDescription>
                </Field>
              ))}
            </div>
          </FieldGroup>
        ))}
        <p className="rounded-md border bg-surface-subtle/60 px-3 py-2 t-meta text-muted-foreground">
          Péremption proche : {settings.expiry_days} jours. Ce seuil est commun à la préparation et aux livraisons ; il se règle dans
          les paramètres de livraison.
        </p>
      </DialogBody>
      <DialogFooter>
        <Button type="button" variant="outline" onClick={onCancel}>
          Annuler
        </Button>
        <Button type="submit" disabled={loading}>
          {loading && <LoaderCircle className="animate-spin" />}
          Enregistrer
        </Button>
      </DialogFooter>
    </form>
  );
}
