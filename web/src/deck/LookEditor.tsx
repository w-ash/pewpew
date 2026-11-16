import { Field } from "@ark-ui/react/field";
import { useRef, useState } from "react";
import { LEVEL_ABOUT, LEVEL_PERCENTS, SHUFFLE_ABOUT, deleteReason, FADE_SECONDS, findLook, favoriteReason, freeName, holdReason, levelText, nameHint, ownFadeText, renameReason, type LooksState } from "../aura/looks";
import type { TriggersState } from "../aura/triggers";
import { useRefusal, useSender, type Refusal } from "../wire/store";
import { Button } from "../design/Button";
import { DisclosureButton, DisclosureNote, useDisclosure } from "../design/Disclosure";
import { Icon } from "../design/Icon";
import { Select } from "../design/Select";
import { Switch } from "../design/Switch";
import { disarmAll } from "../design/useArm";
import { useOnChange } from "../design/useOnChange";
import type { Awaited } from "./LookPanel";

/** The engine's latest `refusal`, shown until the list of looks or `key` changes. */
function useShown(refusal: Refusal | null, looks: LooksState, key: unknown): Refusal | null {
  const [shown, setShown] = useState<Refusal | null>(null);
  useOnChange(refusal, () => setShown(refusal));
  // A save, delete or cycle that went through changes the list: the refusal is over.
  useOnChange(looks.items, () => setShown(null));
  useOnChange(looks.favorites, () => setShown(null));
  useOnChange(key, () => setShown(null));
  return shown;
}

/** "save as new…": a new name for what plays, one no look has (`tide 2`), unless someone is typing in the
 * box; it says what a name needs as it is typed. "save as new" saves it under the name; a name a look has
 * makes it "overwrite", in two presses; Enter in the box presses it, and `onSave` gets what the save waits
 * for; the look keeps the level that plays, and never the brightness. While what plays is a draft (a made
 * look), the box starts empty, the name it offers shown in it, and an empty box keeps it
 * under that name, as the header's save does. It is the header's form, so its button is secondary: save
 * stays the header's one primary. While a cue holds a look, a save waits and says why: what plays is not
 * the operator's. */
export function LookEditor({ looks, triggers, onSave }: { looks: LooksState; triggers: TriggersState | null; onSave(done: Awaited): void }) {
  const sender = useSender();
  const following = looks.current ? freeName(looks, looks.current) : "";
  const [name, setName] = useState(following);
  const [typing, setTyping] = useState(false);
  const save = useRef<HTMLButtonElement>(null);
  useOnChange(following, () => {
    if (!typing) setName(following);
  });
  const trimmed = name.trim();
  const refusal = useRefusal("save");
  const shown = useShown(refusal, looks, name);
  const item = findLook(looks, name);
  const hint = nameHint(trimmed);
  const held = holdReason(triggers, "save");
  return (
    <Field.Root className="look-editor fields look-form" aria-label="save as new" invalid={shown !== null || hint !== null}>
      <div className="row wrap">
        <Field.Input
          className="look-name"
          value={name}
          maxLength={32}
          placeholder={looks.offered ?? "look name"}
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          aria-label="look name"
          enterKeyHint="done"
          onFocus={() => setTyping(true)}
          onBlur={() => setTyping(false)}
          onChange={(e) => {
            disarmAll();
            setName(e.currentTarget.value);
          }}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            save.current?.click();
          }}
        />
        <Button
          ref={save}
          disabled={(!trimmed && !looks.offered) || hint !== null || held !== null}
          confirm="again to overwrite"
          twoPress={!!item}
          disarmOn={refusal}
          onPress={() => {
            onSave((l) => (l.current !== null && (!trimmed || l.current === trimmed) && !l.changed ? `${l.current} saved` : null));
            sender.send({ type: "save", name: trimmed || null, fade: null });
          }}
        >
          {item ? "overwrite" : "save as new"}
        </Button>
      </div>
      {held && <p className="note">{held}</p>}
      <Field.ErrorText>{shown?.reason ?? hint}</Field.ErrorText>
    </Field.Root>
  );
}

/** "rename…": the current look's name in a box, its text selected; it says what a name needs as it is
 * typed, and a name another look has. "rename" is off while the name is empty, unchanged or not one. Enter
 * in the box presses it, and `onRename` gets what the rename waits for. The look keeps its place and its
 * settings; a rename acts at once on the file alone, leaving unsaved edits unsaved. */
export function LookRename({ looks, onRename }: { looks: LooksState; onRename(done: Awaited): void }) {
  const sender = useSender();
  // The look the form opened on: the panel closes the form if another look becomes current.
  const [from] = useState(looks.current ?? "");
  const [name, setName] = useState(from);
  const rename = useRef<HTMLButtonElement>(null);
  const trimmed = name.trim();
  const refusal = useRefusal("rename");
  const shown = useShown(refusal, looks, name);
  const hint = nameHint(trimmed) ?? (trimmed !== from && findLook(looks, trimmed) ? "a look has that name" : null);
  return (
    <Field.Root className="look-editor fields look-form" aria-label="rename" invalid={shown !== null || hint !== null}>
      <div className="row wrap">
        <Field.Input
          className="look-name"
          value={name}
          maxLength={32}
          autoComplete="off"
          autoCapitalize="off"
          spellCheck={false}
          aria-label="new name"
          enterKeyHint="done"
          onChange={(e) => {
            disarmAll();
            setName(e.currentTarget.value);
          }}
          onKeyDown={(e) => {
            if (e.key !== "Enter") return;
            e.preventDefault();
            rename.current?.click();
          }}
        />
        <Button
          ref={rename}
          disabled={!trimmed || trimmed === from || hint !== null}
          onPress={() => {
            onRename((l) => (l.current === trimmed && !findLook(l, from) ? `renamed to ${trimmed}` : null));
            sender.send({ type: "rename", name: from, to: trimmed });
          }}
        >
          rename
        </Button>
      </div>
      <Field.ErrorText>{shown?.reason ?? hint}</Field.ErrorText>
    </Field.Root>
  );
}

/** The current look's settings, behind its "⋯": its own fade, which a press at "fade: as saved" and shuffle
 * take into it, its own level, a percent the brightness multiplies (its "?" says so), whether shuffle plays it (the "?" after its words says what that means; the deck's shuffle row has its timings), whether it is a
 * favorite, one of the deck's row (off at the most, with the reason), then
 * its actions on one row:
 * "save as new…" (`onSaveAs`), "rename…" (`onRename`), and at the column's edge revert, the saved look again with no fade, while it
 * is changed, and delete, last; each of those two in two presses. The fade, level, shuffle and delete act at once on the file alone, leaving unsaved edits unsaved
 * (the look plays at a new level at once);
 * while a cue holds a look, they wait and say why. Rename and delete are off while a cue plays the look, and a press
 * says why at once. A revert or a delete gives `onDone` what it waits for. A refusal, or why delete is off,
 * is an alert: focus stays on what was pressed. */
export function LookSettings({ looks, triggers, onSaveAs, onRename, onDone }: { looks: LooksState; triggers: TriggersState | null; onSaveAs(): void; onRename(): void; onDone(done: Awaited): void }) {
  const sender = useSender();
  const current = findLook(looks, looks.current ?? "");
  const refusal = useRefusal("fade", "level", "delete", "cycle", "favorite");
  const shown = useShown(refusal, looks, looks.current);
  const [told, setTold] = useState<string | null>(null);
  const about = useDisclosure();
  const levelAbout = useDisclosure();
  useOnChange(looks.current, () => setTold(null));
  if (!current) return null;
  const { name } = current;
  const held = holdReason(triggers, "change it");
  const cued = deleteReason(triggers, name);
  const named = renameReason(triggers, name);
  const reason = told ?? shown?.reason;
  const favorite = looks.favorites.includes(name);
  const full = favoriteReason(looks, name);
  const fades = FADE_SECONDS.includes(current.fade) ? FADE_SECONDS : [...FADE_SECONDS, current.fade].sort((a, b) => a - b);
  const own = Math.round(current.level * 100);
  const levels = LEVEL_PERCENTS.includes(own) ? LEVEL_PERCENTS : [...LEVEL_PERCENTS, own].sort((a, b) => b - a);
  return (
    <div className="look-editor fields look-settings" role="group" aria-label={`${name} settings`}>
      <Select
        items={fades.map((s) => ({ value: String(s), label: ownFadeText(s) }))}
        value={String(current.fade)}
        disabled={held !== null}
        onChange={(s) => sender.send({ type: "fade", name, fade: Number(s) })}
        label={`${name}'s own fade`}
      />
      <div className="row look-level">
        <Select
          items={levels.map((p) => ({ value: String(p), label: levelText(p / 100) }))}
          value={String(own)}
          disabled={held !== null}
          onChange={(p) => sender.send({ type: "level", name, level: Number(p) / 100 })}
          label={`${name}'s level`}
        />
        <DisclosureButton disclosure={levelAbout} label={`about ${name}'s level`} />
      </div>
      <DisclosureNote disclosure={levelAbout}>{LEVEL_ABOUT}</DisclosureNote>
      <Switch
        checked={current.cycle}
        disabled={held !== null}
        onChange={(on) => sender.send({ type: "cycle", name, on })}
        after={<DisclosureButton disclosure={about} label="about shuffle" />}
      >
        <Icon name="cycle" /> {name} in shuffle
      </Switch>
      <DisclosureNote disclosure={about}>{SHUFFLE_ABOUT}</DisclosureNote>
      <Switch checked={favorite} disabled={held !== null || full !== null} onChange={(on) => sender.send({ type: "favorite", name, on })}>
        <Icon name="star" /> {name} a favorite
      </Switch>
      {full && <p className="note">{full}</p>}
      <div className="row wrap look-lossy">
        <Button variant="tertiary" onPress={onSaveAs}>
          save as new…
        </Button>
        <Button variant="tertiary" disabled={held !== null} aria-disabled={named !== null || undefined} onPress={() => (named ? setTold(named) : onRename())}>
          rename…
        </Button>
        {looks.changed && (
          <Button
            variant="tertiary"
            confirm="again to revert"
            onPress={() => {
              onDone((l) => (l.current === name && !l.changed ? `${name} reverted` : null));
              sender.send({ type: "recall", name, fade: 0 });
            }}
          >
            revert
          </Button>
        )}
        <Button
          variant="tertiary"
          tone="danger"
          className="delete"
          disabled={held !== null}
          aria-disabled={cued !== null || undefined}
          confirm="again to delete"
          twoPress={cued === null}
          disarmOn={refusal}
          onPress={() => {
            if (cued) return setTold(cued);
            onDone((l) => (findLook(l, name) ? null : `${name} deleted`));
            sender.send({ type: "delete", name });
          }}
        >
          delete
        </Button>
      </div>
      {held && <p className="note">{held}</p>}
      {reason && (
        <p className="refusal" role="alert">
          {reason}
        </p>
      )}
    </div>
  );
}
