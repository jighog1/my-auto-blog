import type { CollectionEntry } from "astro:content";
import getSortedPosts from "./getSortedPosts";
import { tagIdentity } from "./slugify";
import getUniqueTags from "./getUniqueTags";

const getPostsByTag = (posts: CollectionEntry<"blog">[], tag: string) => {
  const canonical = getUniqueTags(posts).find(item => item.tag === tag);
  if (!canonical) return [];
  const identity = tagIdentity(canonical.tagName);
  return getSortedPosts(
    posts.filter(post =>
      post.data.tags.some(name => tagIdentity(name) === identity)
    )
  );
};

export default getPostsByTag;
