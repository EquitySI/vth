import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import { botDelete, defaultName, departmentCreate, departmentDelete, departmentEdit, departmentShow, departmentsList, validateDepartmentId } from "../../api/bots";
import type { Department } from "../../api/bots-types";
import type { BotListItem } from "../../design/contract/bots";
import { Button, Checkbox, Dialog, Menu, Notice, Select, Skeleton, Stack, Text, TextField } from "../../design/primitives";
import type { BotGroup } from "../../screens/bots/bots";
import type { BotsManage } from "../../screens/bots/manage";

// The bots list's own changes (Spec 31 sections 7.3, 7.4 and 10.3): delete a bot, and make, rename and remove a
// department. Each is one `vth` command through the same gateway as the rest of the page; the list is read again after it.

type Open =
  | { kind: "deleteBot"; bot: BotListItem }
  | { kind: "newDepartment" }
  | { kind: "editDepartment"; group: BotGroup }
  | { kind: "deleteDepartment"; group: BotGroup };

const errorText = (error: unknown): string => (error instanceof Error ? error.message : "The PC did not answer.");

/** The id a department name makes: lowercase letters, digits and single hyphens, at most 32 long. */
export function idFromName(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+/, "")
    .slice(0, 32)
    .replace(/-+$/, "");
}

/** The menus and the dialogs for the Bots page. `onChanged` runs after a command succeeded, so the page reads again. */
export function useBotsAdmin(onChanged: () => void): { manage: BotsManage; dialogs: ReactNode } {
  const [open, setOpen] = useState<Open | null>(null);
  const close = useCallback(() => setOpen(null), []);
  const done = useCallback(() => {
    setOpen(null);
    onChanged();
  }, [onChanged]);
  const manage = useMemo<BotsManage>(
    () => ({
      rowMenu: (bot) =>
        bot.kind === "father" ? null : (
          <Menu
            label={`Actions for ${bot.name}`}
            icon="more"
            iconOnly
            look="ghost"
            align="end"
            groups={[{ id: "bot", items: [{ id: "delete", label: "Delete bot", icon: "trash", danger: true }] }]}
            onPick={() => setOpen({ kind: "deleteBot", bot })}
          />
        ),
      groupMenu: (group) => (
        <Menu
          label={`Actions for ${group.title}`}
          icon="more"
          iconOnly
          look="ghost"
          align="start"
          groups={[
            {
              id: "department",
              items: [
                { id: "edit", label: "Edit department", icon: "edit" },
                { id: "delete", label: "Delete department", icon: "trash", danger: true },
              ],
            },
          ]}
          onPick={(id) => setOpen({ kind: id === "edit" ? "editDepartment" : "deleteDepartment", group })}
        />
      ),
      newDepartment: () => <Button icon="plus" variant="secondary" label="New department" popup="dialog" onPress={() => setOpen({ kind: "newDepartment" })} />,
      askDelete: (bot) => setOpen(bot.kind === "father" ? null : { kind: "deleteBot", bot }),
    }),
    [],
  );
  let dialogs: ReactNode = null;
  if (open?.kind === "deleteBot") {
    dialogs = <DeleteBotDialog bot={open.bot} onClose={close} onDone={done} />;
  } else if (open?.kind === "newDepartment") {
    dialogs = <NewDepartmentDialog onClose={close} onDone={done} />;
  } else if (open?.kind === "editDepartment") {
    dialogs = <EditDepartmentDialog group={open.group} onClose={close} onDone={done} />;
  } else if (open?.kind === "deleteDepartment") {
    dialogs = <DeleteDepartmentDialog group={open.group} onClose={close} onDone={done} />;
  }
  return { manage, dialogs };
}

interface DialogProps {
  onClose: () => void;
  onDone: () => void;
}

/** Delete bot: the folder moves to `bots/.trash` and the chats stay; "Delete for good" adds `--purge`. The text under the title says
 * what the box ticked or not does. */
export function DeleteBotDialog({ bot, onClose, onDone }: DialogProps & { bot: Pick<BotListItem, "id" | "name"> }) {
  const [purge, setPurge] = useState(false);
  const [sending, setSending] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const send = () => {
    setSending(true);
    setRefusal(null);
    botDelete(bot.id, purge).then(onDone, (error: unknown) => {
      setRefusal(errorText(error));
      setSending(false);
    });
  };
  return (
    <Dialog
      title={`Delete ${bot.name}?`}
      tone="danger"
      icon="trash"
      dismissible={!sending}
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" label="Cancel" disabled={sending} onPress={onClose} />
          <Button label={purge ? "Delete for good" : "Delete bot"} icon="trash" variant="danger" busy={sending} disabled={sending} onPress={send} />
        </>
      }
    >
      <Stack gap={3}>
        {refusal ? (
          <Notice tone="danger" title="The bot was not deleted">
            {refusal}
          </Notice>
        ) : null}
        <Text>{purge ? "The bot directory is removed from the disk. Its chats stay." : "The bot directory moves to bots/.trash. Its chats stay."}</Text>
        <Checkbox
          label="Delete for good"
          hint="The directory is removed from the disk and cannot be brought back. The chats still stay."
          checked={purge}
          onChange={setPurge}
          disabled={sending}
        />
      </Stack>
    </Dialog>
  );
}

/** New department: a name, an id (made from the name until it is typed over) and what it is for. */
export function NewDepartmentDialog({ onClose, onDone }: DialogProps) {
  const [name, setName] = useState("");
  const [id, setId] = useState("");
  const [idTyped, setIdTyped] = useState(false);
  const [description, setDescription] = useState("");
  const [sending, setSending] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const shownId = idTyped ? id : idFromName(name);
  const problem = shownId === "" ? null : validateDepartmentId(shownId);
  const send = () => {
    setSending(true);
    setRefusal(null);
    departmentCreate({ id: shownId, name: name.trim() === "" ? defaultName(shownId) : name.trim(), ...(description.trim() === "" ? {} : { description: description.trim() }) }).then(onDone, (error: unknown) => {
      setRefusal(errorText(error));
      setSending(false);
    });
  };
  return (
    <Dialog
      title="New department"
      icon="plus"
      dismissible={!sending}
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" label="Cancel" disabled={sending} onPress={onClose} />
          <Button label="Create department" icon="plus" busy={sending} disabled={sending || shownId === "" || problem !== null} onPress={send} />
        </>
      }
    >
      <Stack gap={3}>
        {refusal ? (
          <Notice tone="danger" title="The department was not created">
            {refusal}
          </Notice>
        ) : null}
        <TextField label="Name" value={name} onChange={setName} placeholder="Research" maxLength={80} />
        <TextField
          label="Id"
          value={shownId}
          mono
          onChange={(value) => {
            setId(value);
            setIdTyped(true);
          }}
          hint="Lowercase letters, digits and hyphens. It cannot be changed later."
          error={problem ?? undefined}
        />
        <TextField label="What it is for" value={description} onChange={setDescription} maxLength={200} />
      </Stack>
    </Dialog>
  );
}

/** Edit department: its name, what it is for, and which of its bots is the head. */
export function EditDepartmentDialog({ group, onClose, onDone }: DialogProps & { group: BotGroup }) {
  const [loaded, setLoaded] = useState<Department | null>(null);
  const [name, setName] = useState(group.title);
  const [description, setDescription] = useState("");
  const [head, setHead] = useState("");
  const [sending, setSending] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  useEffect(() => {
    let live = true;
    departmentShow(group.id).then(
      (department) => {
        if (!live) return;
        setLoaded(department);
        setName(department.name);
        setDescription(department.description);
        setHead(department.head ?? "");
      },
      (error: unknown) => live && setRefusal(errorText(error)),
    );
    return () => {
      live = false;
    };
  }, [group.id]);
  const changed = loaded !== null && (name.trim() !== loaded.name || description.trim() !== loaded.description || head !== (loaded.head ?? ""));
  const send = () => {
    if (!loaded) return;
    setSending(true);
    setRefusal(null);
    departmentEdit(group.id, {
      ...(name.trim() !== loaded.name ? { name: name.trim() } : {}),
      ...(description.trim() !== loaded.description ? { description: description.trim() } : {}),
      ...(head === (loaded.head ?? "") ? {} : head === "" ? { clearHead: true } : { head }),
    }).then(onDone, (error: unknown) => {
      setRefusal(errorText(error));
      setSending(false);
    });
  };
  return (
    <Dialog
      title={`Edit ${group.title}`}
      icon="edit"
      dismissible={!sending}
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" label="Cancel" disabled={sending} onPress={onClose} />
          <Button label="Save" busy={sending} disabled={sending || !changed || name.trim() === ""} onPress={send} />
        </>
      }
    >
      <Stack gap={3}>
        {refusal ? (
          <Notice tone="danger" title="The department was not saved">
            {refusal}
          </Notice>
        ) : null}
        {loaded === null && refusal === null ? (
          <Skeleton label="Loading the department" rows={3} />
        ) : (
          <>
            <TextField label="Name" value={name} onChange={setName} maxLength={80} disabled={loaded === null} />
            <TextField label="What it is for" value={description} onChange={setDescription} maxLength={200} disabled={loaded === null} />
            <Select
              label="Head"
              value={head}
              onChange={setHead}
              disabled={loaded === null}
              options={[{ value: "", label: "No head" }, ...group.items.map((bot) => ({ value: bot.id, label: bot.name }))]}
              hint={group.items.length === 0 ? "A department with no bots has no head to pick." : undefined}
            />
          </>
        )}
      </Stack>
    </Dialog>
  );
}

const LEAVE = "";

/** Delete department: with bots in it, the choice is to move them to another department or leave them with none. */
export function DeleteDepartmentDialog({ group, onClose, onDone }: DialogProps & { group: BotGroup }) {
  const members = group.items.length;
  const [others, setOthers] = useState<Department[] | null>(members === 0 ? [] : null);
  const [target, setTarget] = useState(LEAVE);
  const [sending, setSending] = useState(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  useEffect(() => {
    if (members === 0) return;
    let live = true;
    departmentsList().then(
      (list) => live && setOthers(list.items.filter((department) => department.id !== group.id)),
      (error: unknown) => {
        if (live) {
          setOthers([]);
          setRefusal(errorText(error));
        }
      },
    );
    return () => {
      live = false;
    };
  }, [group.id, members]);
  const send = () => {
    setSending(true);
    setRefusal(null);
    const how = members === 0 ? undefined : target === LEAVE ? { force: true } : { moveTo: target };
    departmentDelete(group.id, how).then(onDone, (error: unknown) => {
      setRefusal(errorText(error));
      setSending(false);
    });
  };
  return (
    <Dialog
      title={`Delete ${group.title}?`}
      tone="danger"
      icon="trash"
      dismissible={!sending}
      onClose={onClose}
      actions={
        <>
          <Button variant="ghost" label="Cancel" disabled={sending} onPress={onClose} />
          <Button label="Delete department" icon="trash" variant="danger" busy={sending} disabled={sending || others === null} onPress={send} />
        </>
      }
    >
      <Stack gap={3}>
        {refusal ? (
          <Notice tone="danger" title="The department was not deleted">
            {refusal}
          </Notice>
        ) : null}
        {members === 0 ? (
          <Text>The department has no bots. Deleting it removes the department only.</Text>
        ) : others === null ? (
          <Skeleton label="Loading the departments" rows={2} />
        ) : (
          <>
            <Text>{`${group.title} has ${members === 1 ? "1 bot" : `${members} bots`}. The bots are not deleted.`}</Text>
            <Select
              label="What happens to its bots"
              value={target}
              onChange={setTarget}
              disabled={sending}
              options={[
                { value: LEAVE, label: "Leave them without a department" },
                ...others.map((department) => ({ value: department.id, label: `Move the bots to ${department.name}` })),
              ]}
            />
          </>
        )}
      </Stack>
    </Dialog>
  );
}
