import {
  IconBrandYoutube,
  IconFileDescription,
  IconFileText,
  IconNews,
  IconUserEdit,
  IconWorld,
  type Icon,
} from "@tabler/icons-react";

// A topic's source_type ("web_news", "video", "blog", "own_topic", ...) as a
// short label and an icon. One definition for every screen that shows topics.
export interface SourceTypeInfo {
  label: string;
  icon: Icon;
}

export function sourceTypeInfo(value: string | null | undefined): SourceTypeInfo {
  const raw = (value ?? "").toLowerCase();
  if (raw === "own_topic") return { label: "Own topic", icon: IconUserEdit };
  // Found by the Research Agent's web search when the blog sources gave too few topics.
  if (raw === "web_news") return { label: "Web search", icon: IconWorld };
  if (raw.includes("news")) return { label: "News", icon: IconNews };
  if (raw.includes("video") || raw.includes("youtube")) return { label: "Video", icon: IconBrandYoutube };
  if (raw.includes("blog")) return { label: "Blog", icon: IconFileDescription };
  if (raw.includes("report")) return { label: "Report", icon: IconFileText };
  const words = raw.replace(/[_-]+/g, " ").trim();
  return {
    label: words ? words.charAt(0).toUpperCase() + words.slice(1) : "Web",
    icon: IconWorld,
  };
}
