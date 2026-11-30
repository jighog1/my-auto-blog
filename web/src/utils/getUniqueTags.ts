import type { CollectionEntry } from "astro:content";
import { normalizeTag, slugifyStr, tagIdentity } from "./slugify";
import postFilter from "./postFilter";

interface Tag {
  tag: string;
  tagName: string;
}

const getUniqueTags = (posts: CollectionEntry<"blog">[]) => {
  const names = posts
    .filter(postFilter)
    .flatMap(post => post.data.tags)
    .map(normalizeTag);
  const canonical = new Map<string, string>();
  const spaces = (value: string) => (value.match(/\s/g) ?? []).length;
  for (const name of names) {
    const key = tagIdentity(name);
    const previous = canonical.get(key);
    if (!previous || spaces(name) > spaces(previous)) canonical.set(key, name);
  }
  return [...canonical.values()]
    .map(tagName => ({ tag: slugifyStr(tagName), tagName }))
    .sort((a: Tag, b: Tag) => a.tag.localeCompare(b.tag));
};

export default getUniqueTags;
