import {
  IconBookmark,
  IconBrandLinkedin,
  IconBrandYoutube,
  IconBulb,
  IconCalendarEvent,
  IconChecklist,
  IconClipboardCheck,
  IconFilePlus,
  IconFileText,
  IconFiles,
  IconFolder,
  IconHash,
  IconLinkOff,
  IconListDetails,
  IconMessagePlus,
  IconNotebook,
  IconPencil,
  IconPhoto,
  IconPilcrow,
  IconRefresh,
  IconSearch,
  IconSend,
  IconStar,
  IconTelescope,
  IconVideo,
  type Icon,
} from "@tabler/icons-react";

// The message box's "/" commands: typing "/" at the start of a message (or pressing the "/" button) lists them, as
// Claude does. Most put the start of a request in the box for the person to finish and send; a few act at once (add
// files, a folder, a new chat). The post ones name the post and version shown in the work panel, when there is one.

export type CommandGroup = "Agents" | "Posts" | "Look up" | "Files" | "Notebook" | "Chat";
export type CommandAction = "files" | "folder" | "new";

export interface Command {
  /** Typed after "/". */
  name: string;
  title: string;
  /** A second line, when the title needs one. */
  hint?: string;
  group: CommandGroup;
  icon: Icon;
  /** Put in the message box: the person finishes it and sends. */
  text?: string;
  /** Or done at once. */
  action?: CommandAction;
}

export interface CommandContext {
  /** The post and version shown in the work panel, and whether that version has an image. */
  post: { id: number; version: number | null; hasImage: boolean } | null;
  /** The chat has files. */
  hasFiles: boolean;
}

export const GROUP_ORDER: CommandGroup[] = ["Agents", "Posts", "Look up", "Files", "Notebook", "Chat"];

/** What asks for a version's image, from the "/" menu and the Post tab's button. A message like this makes it without a
 * "Go ahead?" card when the version has none yet (backend/agent/tools/posts.py IMAGE_ASKED_RE). */
export const imageRequest = (postId: number, version: number | null) =>
  `Generate the image for post ${postId}${version ? ` version ${version}` : ""}.`;

/** What asks to put an approved post on LinkedIn, now or at a time (India time, "YYYY-MM-DD HH:mm"). Both always show a
 * "Go ahead?" card first (backend/agent/tools/posts.py). */
export const publishRequest = (postId: number) => `Publish post ${postId} on LinkedIn now.`;
export const scheduleRequest = (postId: number, whenIst: string) => `Schedule post ${postId} for ${whenIst} (India time).`;

/** Asks to take a posted post off LinkedIn (Marketing Head, Director, Admin); it asks first too. */
export const removeRequest = (postId: number) => `Remove post ${postId} from LinkedIn.`;

export function commandList({ post, hasFiles }: CommandContext): Command[] {
  const ref = post ? `post ${post.id}${post.version ? ` version ${post.version}` : ""}` : null;
  const list: (Command | false)[] = [
    {
      name: "research",
      group: "Agents",
      icon: IconTelescope,
      title: "Research Agent",
      hint: "Asks for the industry and how many topics, then finds them; takes a few minutes",
      // A message that starts like this runs it without a "Go ahead?" card, once its questions are answered
      // (backend/agent/tools/research.py ASKED_RE).
      text: "Run the Research Agent to find new topics.",
    },
    {
      name: "video",
      group: "Agents",
      icon: IconBrandYoutube,
      title: "Video Agent",
      hint: "Asks for the industry and how many videos, then finds new ones; takes about a minute",
      // As above (backend/agent/tools/videos.py ASKED_RE).
      text: "Run the Video Agent to find new videos.",
    },
    {
      name: "selected",
      group: "Agents",
      icon: IconStar,
      title: "Selected topics",
      hint: "Shows only the topics you selected",
      text: "Show my selected topics.",
    },
    { name: "post", group: "Posts", icon: IconFilePlus, title: "Make a post from a topic", text: "Make a LinkedIn post from topic " },
    {
      name: "change",
      group: "Posts",
      icon: IconPencil,
      title: ref ? `Change ${ref}` : "Change a post",
      text: ref ? `In ${ref}, ` : "In post ",
    },
    Boolean(ref) && {
      name: "paragraph",
      group: "Posts",
      icon: IconPilcrow,
      title: `Change one paragraph of ${ref}`,
      hint: "Or point at it in the Post tab: Ask about this",
      text: `In ${ref}, change paragraph `,
    },
    {
      name: "check",
      group: "Posts",
      icon: IconChecklist,
      title: ref ? `Check ${ref}` : "Check a post against the rules",
      text: ref ? `Check ${ref} against Marketing's rules and the notebook.` : "Check post ",
    },
    {
      name: "hashtags",
      group: "Posts",
      icon: IconHash,
      title: "Change the hashtags",
      text: ref ? `Change the hashtags of ${ref} to ` : "Change the hashtags of post ",
    },
    {
      name: "image",
      group: "Posts",
      icon: IconPhoto,
      title: ref ? `Generate the image for ${ref}` : "Generate a post's image",
      hint: post?.hasImage ? "Replaces the image it has; it asks you first" : "Takes about a minute; it shows in the Post tab",
      text: post ? imageRequest(post.id, post.version) : "Generate the image for post ",
    },
    {
      name: "fresh",
      group: "Posts",
      icon: IconRefresh,
      title: "Write a fresh version",
      hint: "Adds a version; it asks you first",
      text: post ? `Write a fresh version of post ${post.id}.` : "Write a fresh version of post ",
    },
    {
      name: "submit",
      group: "Posts",
      icon: IconSend,
      title: "Send a post for review",
      hint: "It asks you first",
      text: ref ? `Submit ${ref} for review.` : "Submit post ",
    },
    {
      name: "publish",
      group: "Posts",
      icon: IconBrandLinkedin,
      title: post ? `Put post ${post.id} on LinkedIn now` : "Put a post on LinkedIn now",
      hint: post
        ? "Once the Director approved it; it asks you first"
        : "Shows the approved posts to pick from; it asks you first",
      text: post ? publishRequest(post.id) : "Publish a post on LinkedIn now.",
    },
    {
      name: "schedule",
      group: "Posts",
      icon: IconCalendarEvent,
      title: post ? `Schedule post ${post.id}` : "Schedule a post",
      hint: post
        ? "Say the day and the time (India time); it asks you first"
        : "Shows the approved posts to pick from; it asks you first",
      text: post ? `Schedule post ${post.id} for ` : "Schedule a post on LinkedIn.",
    },
    {
      name: "remove-post",
      group: "Posts",
      icon: IconLinkOff,
      title: "Remove a post from LinkedIn",
      hint: "Marketing Head, Director or Admin; pick the post, and it asks you first",
      text: "Remove a post from LinkedIn.",
    },
    {
      name: "caption",
      group: "Posts",
      icon: IconVideo,
      title: "Write or change a video's caption",
      hint: "From what is said in the video; say what you want it to focus on",
      text: "Write the LinkedIn caption for the video ",
    },
    {
      name: "submit-video",
      group: "Posts",
      icon: IconSend,
      title: "Send a video for approval",
      hint: "With its caption as it is now; it asks you first",
      text: "Send for approval the video ",
    },
    {
      name: "post-video",
      group: "Posts",
      icon: IconBrandLinkedin,
      title: "Post a video on LinkedIn",
      hint: "Once the Director approved it; it asks you first",
      text: "Post on LinkedIn now the video ",
    },
    {
      name: "schedule-video",
      group: "Posts",
      icon: IconCalendarEvent,
      title: "Schedule a video",
      hint: "Say the video, the day and the time (India time); it asks you first",
      text: "Schedule the video ",
    },
    {
      name: "remove-video",
      group: "Posts",
      icon: IconLinkOff,
      title: "Delete a video from LinkedIn",
      hint: "Marketing Head, Director or Admin; pick the video, and it asks you first",
      text: "Delete a video from LinkedIn.",
    },
    {
      name: "alltopics",
      group: "Look up",
      icon: IconBulb,
      title: "All topics",
      hint: "Every topic in the app, newest first; click one to see it, select it or make a post",
      text: "Show all the topics.",
    },
    { name: "topics", group: "Look up", icon: IconSearch, title: "Find topics to post about", text: "Show me the best topics from the last two weeks." },
    { name: "posts", group: "Look up", icon: IconFileText, title: "Find posts", text: "Show me my posts that are still being written." },
    {
      name: "approved",
      group: "Look up",
      icon: IconBrandLinkedin,
      title: "Approved posts",
      hint: "Ready to post; click one to see it, post it or schedule it",
      text: "Show the approved posts that are ready to post.",
    },
    {
      name: "pending",
      group: "Look up",
      icon: IconClipboardCheck,
      title: "Pending approval requests",
      hint: "What waits for your review, and what you sent, each with a preview",
      text: "Show my pending approval requests.",
    },
    { name: "videos", group: "Look up", icon: IconVideo, title: "Find saved videos", text: "Which videos did we save recently?" },
    { name: "files", group: "Files", icon: IconFiles, title: "Add files", hint: "PDF, Word, PowerPoint, Excel, text, images", action: "files" },
    { name: "folder", group: "Files", icon: IconFolder, title: "Add a folder", action: "folder" },
    hasFiles && {
      name: "summarise",
      group: "Files",
      icon: IconListDetails,
      title: "Sum up the files in this chat",
      text: "Summarise the files I added.",
    },
    {
      name: "remember",
      group: "Notebook",
      icon: IconBookmark,
      title: "Save a rule in the notebook",
      hint: "Shared with everyone",
      text: "Remember for every post: ",
    },
    { name: "rules", group: "Notebook", icon: IconNotebook, title: "Show the notebook's rules", text: "What rules does the notebook say we follow?" },
    { name: "new", group: "Chat", icon: IconMessagePlus, title: "Start a new chat", action: "new" },
  ];
  return list.filter((c): c is Command => Boolean(c));
}

/** The commands for what was typed after "/": names that start with it first, then names that contain it, then
 * titles with a word that starts with it ("/sum" finds /summarise, "/rev" finds /submit: "Send a post for review"). */
export function matchCommands(list: Command[], query: string): Command[] {
  const q = query.trim().toLowerCase();
  if (!q) return list;
  const inTitle = (c: Command) =>
    c.title
      .toLowerCase()
      .split(/[^a-z0-9]+/)
      .some((word) => word.startsWith(q));
  const starts = list.filter((c) => c.name.startsWith(q));
  const inName = list.filter((c) => !starts.includes(c) && c.name.includes(q));
  const byTitle = list.filter((c) => !starts.includes(c) && !inName.includes(c) && inTitle(c));
  return [...starts, ...inName, ...byTitle];
}
