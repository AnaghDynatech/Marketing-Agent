import { Button, Loader, Menu, Skeleton } from "@mantine/core";
import { IconDots, IconMessages, IconPencil, IconPlus, IconTrash } from "@tabler/icons-react";
import { Link } from "react-router-dom";
import type { AssistantChat } from "../../api";
import { formatRelative } from "../../lib/format";
import { EmptyPanel } from "../ui/EmptyPanel";
import { IconButton } from "../ui/IconButton";
import { Notice } from "../ui/Notice";

// The person's own chats, newest first (nobody else sees them). New chat on top; rename and delete per chat.
export function ChatList({
  chats,
  activeId,
  liveId,
  error,
  onRetry,
  onNew,
  onRename,
  onDelete,
}: {
  chats: AssistantChat[] | null;
  activeId: number | null;
  /** The chat whose reply is being written on this page. */
  liveId: number | null;
  error: string | null;
  onRetry: () => void;
  onNew: () => void;
  onRename: (chat: AssistantChat) => void;
  onDelete: (chat: AssistantChat) => void;
}) {
  return (
    <nav className="ui-chat-list" aria-label="Your chats">
      <div className="ui-chat-list-head">
        <Button
          fullWidth
          variant="default"
          leftSection={<IconPlus size={18} stroke={1.75} aria-hidden="true" />}
          onClick={onNew}
        >
          New chat
        </Button>
      </div>
      <p className="ui-chat-list-title">Your chats{chats ? ` · ${chats.length}` : ""}</p>
      {error && (
        <Notice tone="error" action={<Button size="compact-sm" variant="default" onClick={onRetry}>Retry</Button>}>
          {error}
        </Notice>
      )}
      {!chats && !error && (
        <div className="ui-chat-list-items" aria-busy="true">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} height={44} radius={10} />
          ))}
        </div>
      )}
      {chats && chats.length === 0 && (
        <EmptyPanel compact icon={IconMessages} title="No chats yet" description="Your chats appear here. Only you can see them." />
      )}
      {chats && chats.length > 0 && (
        <ul className="ui-chat-list-items">
          {chats.map((chat) => {
            const active = chat.id === activeId;
            const working = chat.id === liveId || chat.active_run_id !== null;
            return (
              <li key={chat.id} className="ui-chat-row" data-active={active || undefined}>
                <Link
                  to={`/assistant/${chat.id}`}
                  className="ui-chat-link"
                  aria-current={active ? "page" : undefined}
                >
                  <span className="ui-chat-title">{chat.title}</span>
                  <span className="ui-chat-meta">
                    {working ? (
                      <>
                        <Loader size={10} aria-hidden="true" /> Answering…
                      </>
                    ) : (
                      formatRelative(chat.updated_at)
                    )}
                  </span>
                </Link>
                <Menu position="bottom-end" width={180}>
                  <Menu.Target>
                    <IconButton label={`More for “${chat.title}”`} noTooltip className="ui-chat-menu">
                      <IconDots size={16} stroke={1.75} aria-hidden="true" />
                    </IconButton>
                  </Menu.Target>
                  <Menu.Dropdown>
                    <Menu.Item leftSection={<IconPencil size={16} stroke={1.75} aria-hidden="true" />} onClick={() => onRename(chat)}>
                      Rename
                    </Menu.Item>
                    <Menu.Item
                      data-danger
                      leftSection={<IconTrash size={16} stroke={1.75} aria-hidden="true" />}
                      onClick={() => onDelete(chat)}
                    >
                      Delete
                    </Menu.Item>
                  </Menu.Dropdown>
                </Menu>
              </li>
            );
          })}
        </ul>
      )}
    </nav>
  );
}
