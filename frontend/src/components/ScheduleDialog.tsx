import { useState, type ReactNode } from "react";
import { Button, Modal } from "@mantine/core";
import { DateTimePicker } from "@mantine/dates";
import { IconCalendarEvent } from "@tabler/icons-react";

// The current IST wall-clock time as "YYYY-MM-DD HH:mm:ss": what the picker takes as its earliest choice.
const nowInIst = () => new Date().toLocaleString("sv-SE", { timeZone: "Asia/Kolkata" });

// Schedule (or change the time of) an approved post or video: the person picks an IST time and the app reminds people
// then. The app doesn't post to LinkedIn itself. Used by the Approved page and the saved videos' dialogs.
export function ScheduleDialog({
  opened,
  note,
  busy,
  onClose,
  onSchedule,
}: {
  opened: boolean;
  /** What is scheduled and who gets the reminder. */
  note: ReactNode;
  busy: boolean;
  onClose: () => void;
  /** The picked time in IST, as "YYYY-MM-DD HH:mm". */
  onSchedule: (whenIst: string) => void;
}) {
  return (
    <Modal opened={opened} onClose={() => !busy && onClose()} title="Schedule" size={480} centered>
      {/* Its own component, so the picked time starts empty each time the dialog opens. */}
      <ScheduleForm note={note} busy={busy} onClose={onClose} onSchedule={onSchedule} />
    </Modal>
  );
}

function ScheduleForm({
  note,
  busy,
  onClose,
  onSchedule,
}: {
  note: ReactNode;
  busy: boolean;
  onClose: () => void;
  onSchedule: (whenIst: string) => void;
}) {
  const [when, setWhen] = useState<string | null>(null);
  return (
    <>
      <p className="ui-source-dialog-note">{note}</p>
      <DateTimePicker
        label="Post at (IST)"
        placeholder="Pick a date and time"
        valueFormat="D MMM YYYY, HH:mm"
        value={when}
        onChange={setWhen}
        minDate={nowInIst()}
        withSeconds={false}
        required
        data-autofocus
      />
      <div className="ui-dialog-footer">
        <Button variant="default" onClick={onClose} disabled={busy}>
          Cancel
        </Button>
        <Button
          loading={busy}
          disabled={!when}
          leftSection={<IconCalendarEvent size={18} stroke={1.75} aria-hidden="true" />}
          onClick={() => when && onSchedule(when.slice(0, 16))}
        >
          Schedule
        </Button>
      </div>
    </>
  );
}
