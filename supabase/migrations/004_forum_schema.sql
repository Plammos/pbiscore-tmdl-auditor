-- 004_forum_schema.sql
-- PBI Score Community Forum — Tables, indexes, RLS, triggers

-- ============================================================
-- 1. FORUM POSTS
-- ============================================================
CREATE TABLE public.forum_posts (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  author_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  category TEXT NOT NULL CHECK (category IN ('questions', 'ideas', 'bugs', 'articles')),
  title TEXT NOT NULL CHECK (char_length(title) BETWEEN 5 AND 200),
  slug TEXT NOT NULL UNIQUE,
  body TEXT NOT NULL CHECK (char_length(body) BETWEEN 10 AND 50000),
  status TEXT NOT NULL DEFAULT 'open' CHECK (status IN (
    'open', 'confirmed', 'resolved', 'closed',
    'em_analise', 'planejado', 'implementado',
    'draft', 'pending_approval', 'published'
  )),
  has_accepted_answer BOOLEAN NOT NULL DEFAULT FALSE,
  vote_score INTEGER NOT NULL DEFAULT 0,
  comment_count INTEGER NOT NULL DEFAULT 0,
  view_count INTEGER NOT NULL DEFAULT 0,
  pinned BOOLEAN NOT NULL DEFAULT FALSE,
  locked BOOLEAN NOT NULL DEFAULT FALSE,
  deleted_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_forum_posts_category_created ON public.forum_posts (category, created_at DESC)
  WHERE deleted_at IS NULL;
CREATE INDEX idx_forum_posts_category_votes ON public.forum_posts (category, vote_score DESC)
  WHERE deleted_at IS NULL;
CREATE INDEX idx_forum_posts_author ON public.forum_posts (author_id);
CREATE INDEX idx_forum_posts_fts ON public.forum_posts
  USING GIN (to_tsvector('english', title || ' ' || body));

ALTER TABLE public.forum_posts ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Public read forum posts" ON public.forum_posts
  FOR SELECT USING (true);
CREATE POLICY "Auth users create posts" ON public.forum_posts
  FOR INSERT WITH CHECK (auth.uid() = author_id);
CREATE POLICY "Authors update own posts" ON public.forum_posts
  FOR UPDATE USING (auth.uid() = author_id AND deleted_at IS NULL);

-- ============================================================
-- 2. FORUM TAGS
-- ============================================================
CREATE TABLE public.forum_tags (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  name TEXT NOT NULL UNIQUE CHECK (char_length(name) BETWEEN 1 AND 50),
  slug TEXT NOT NULL UNIQUE,
  usage_count INTEGER NOT NULL DEFAULT 0,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

ALTER TABLE public.forum_tags ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Public read tags" ON public.forum_tags
  FOR SELECT USING (true);
-- INSERT/UPDATE/DELETE: admin only via supabase_admin (service key)

-- Seed default tags aligned with PBI Score audit dimensions
INSERT INTO public.forum_tags (name, slug) VALUES
  ('DAX', 'dax'),
  ('Nomenclature', 'nomenclature'),
  ('Relationships', 'relationships'),
  ('Governance', 'governance'),
  ('Data Modeling', 'data-modeling'),
  ('Performance', 'performance'),
  ('Best Practices', 'best-practices'),
  ('PBI Score', 'pbi-score');

-- ============================================================
-- 3. FORUM POST TAGS (junction)
-- ============================================================
CREATE TABLE public.forum_post_tags (
  post_id UUID NOT NULL REFERENCES public.forum_posts(id) ON DELETE CASCADE,
  tag_id UUID NOT NULL REFERENCES public.forum_tags(id) ON DELETE CASCADE,
  PRIMARY KEY (post_id, tag_id)
);

CREATE INDEX idx_forum_post_tags_tag ON public.forum_post_tags (tag_id);

ALTER TABLE public.forum_post_tags ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Public read post tags" ON public.forum_post_tags
  FOR SELECT USING (true);
CREATE POLICY "Post authors manage tags" ON public.forum_post_tags
  FOR INSERT WITH CHECK (
    EXISTS (
      SELECT 1 FROM public.forum_posts
      WHERE id = post_id AND author_id = auth.uid()
    )
  );
CREATE POLICY "Post authors remove tags" ON public.forum_post_tags
  FOR DELETE USING (
    EXISTS (
      SELECT 1 FROM public.forum_posts
      WHERE id = post_id AND author_id = auth.uid()
    )
  );

-- ============================================================
-- 4. FORUM COMMENTS
-- ============================================================
CREATE TABLE public.forum_comments (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  post_id UUID NOT NULL REFERENCES public.forum_posts(id) ON DELETE CASCADE,
  author_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  parent_id UUID REFERENCES public.forum_comments(id) ON DELETE CASCADE,
  body TEXT NOT NULL CHECK (char_length(body) BETWEEN 1 AND 10000),
  is_accepted BOOLEAN NOT NULL DEFAULT FALSE,
  vote_score INTEGER NOT NULL DEFAULT 0,
  deleted_at TIMESTAMPTZ,
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_forum_comments_post_created ON public.forum_comments (post_id, created_at);
CREATE INDEX idx_forum_comments_author ON public.forum_comments (author_id);
CREATE INDEX idx_forum_comments_accepted ON public.forum_comments (post_id, is_accepted)
  WHERE is_accepted = TRUE;

ALTER TABLE public.forum_comments ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Public read comments" ON public.forum_comments
  FOR SELECT USING (true);
CREATE POLICY "Auth users create comments" ON public.forum_comments
  FOR INSERT WITH CHECK (auth.uid() = author_id);
CREATE POLICY "Authors update own comments" ON public.forum_comments
  FOR UPDATE USING (auth.uid() = author_id AND deleted_at IS NULL);

-- ============================================================
-- 5. FORUM VOTES
-- ============================================================
CREATE TABLE public.forum_votes (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  user_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  post_id UUID REFERENCES public.forum_posts(id) ON DELETE CASCADE,
  comment_id UUID REFERENCES public.forum_comments(id) ON DELETE CASCADE,
  value SMALLINT NOT NULL CHECK (value IN (-1, 1)),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
  CONSTRAINT vote_one_target CHECK (
    (post_id IS NOT NULL AND comment_id IS NULL) OR
    (post_id IS NULL AND comment_id IS NOT NULL)
  ),
  CONSTRAINT unique_user_post_vote UNIQUE (user_id, post_id),
  CONSTRAINT unique_user_comment_vote UNIQUE (user_id, comment_id)
);

CREATE INDEX idx_forum_votes_post ON public.forum_votes (post_id) WHERE post_id IS NOT NULL;
CREATE INDEX idx_forum_votes_comment ON public.forum_votes (comment_id) WHERE comment_id IS NOT NULL;

ALTER TABLE public.forum_votes ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Users read own votes" ON public.forum_votes
  FOR SELECT USING (auth.uid() = user_id);
CREATE POLICY "Users create votes" ON public.forum_votes
  FOR INSERT WITH CHECK (auth.uid() = user_id);
CREATE POLICY "Users update own votes" ON public.forum_votes
  FOR UPDATE USING (auth.uid() = user_id);
CREATE POLICY "Users delete own votes" ON public.forum_votes
  FOR DELETE USING (auth.uid() = user_id);

-- ============================================================
-- 6. FORUM IMAGES
-- ============================================================
CREATE TABLE public.forum_images (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  uploader_id UUID NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
  post_id UUID REFERENCES public.forum_posts(id) ON DELETE SET NULL,
  storage_path TEXT NOT NULL,
  file_size INTEGER NOT NULL,
  mime_type TEXT NOT NULL CHECK (mime_type IN (
    'image/jpeg', 'image/png', 'image/gif', 'image/webp'
  )),
  created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX idx_forum_images_uploader ON public.forum_images (uploader_id);
CREATE INDEX idx_forum_images_post ON public.forum_images (post_id) WHERE post_id IS NOT NULL;

ALTER TABLE public.forum_images ENABLE ROW LEVEL SECURITY;

CREATE POLICY "Public read forum images" ON public.forum_images
  FOR SELECT USING (true);
CREATE POLICY "Auth users upload images" ON public.forum_images
  FOR INSERT WITH CHECK (auth.uid() = uploader_id);

-- ============================================================
-- 7. TRIGGER FUNCTIONS
-- ============================================================

-- Update vote_score on forum_posts when votes change
CREATE OR REPLACE FUNCTION public.forum_update_post_vote_score()
RETURNS TRIGGER AS $$
DECLARE
  target_post_id UUID;
BEGIN
  target_post_id := COALESCE(NEW.post_id, OLD.post_id);
  IF target_post_id IS NOT NULL THEN
    UPDATE public.forum_posts
    SET vote_score = COALESCE(
      (SELECT SUM(value) FROM public.forum_votes WHERE post_id = target_post_id), 0
    )
    WHERE id = target_post_id;
  END IF;
  RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

CREATE TRIGGER trg_forum_post_vote_score
  AFTER INSERT OR UPDATE OR DELETE ON public.forum_votes
  FOR EACH ROW EXECUTE FUNCTION public.forum_update_post_vote_score();

-- Update vote_score on forum_comments when votes change
CREATE OR REPLACE FUNCTION public.forum_update_comment_vote_score()
RETURNS TRIGGER AS $$
DECLARE
  target_comment_id UUID;
BEGIN
  target_comment_id := COALESCE(NEW.comment_id, OLD.comment_id);
  IF target_comment_id IS NOT NULL THEN
    UPDATE public.forum_comments
    SET vote_score = COALESCE(
      (SELECT SUM(value) FROM public.forum_votes WHERE comment_id = target_comment_id), 0
    )
    WHERE id = target_comment_id;
  END IF;
  RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

CREATE TRIGGER trg_forum_comment_vote_score
  AFTER INSERT OR UPDATE OR DELETE ON public.forum_votes
  FOR EACH ROW EXECUTE FUNCTION public.forum_update_comment_vote_score();

-- Update comment_count on forum_posts
CREATE OR REPLACE FUNCTION public.forum_update_comment_count()
RETURNS TRIGGER AS $$
DECLARE
  target_post_id UUID;
BEGIN
  target_post_id := COALESCE(NEW.post_id, OLD.post_id);
  UPDATE public.forum_posts
  SET comment_count = (
    SELECT COUNT(*) FROM public.forum_comments
    WHERE post_id = target_post_id AND deleted_at IS NULL
  )
  WHERE id = target_post_id;
  RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

CREATE TRIGGER trg_forum_comment_count
  AFTER INSERT OR UPDATE OR DELETE ON public.forum_comments
  FOR EACH ROW EXECUTE FUNCTION public.forum_update_comment_count();

-- Update usage_count on forum_tags
CREATE OR REPLACE FUNCTION public.forum_update_tag_usage_count()
RETURNS TRIGGER AS $$
DECLARE
  target_tag_id UUID;
BEGIN
  target_tag_id := COALESCE(NEW.tag_id, OLD.tag_id);
  UPDATE public.forum_tags
  SET usage_count = (
    SELECT COUNT(*) FROM public.forum_post_tags WHERE tag_id = target_tag_id
  )
  WHERE id = target_tag_id;
  RETURN COALESCE(NEW, OLD);
END;
$$ LANGUAGE plpgsql SECURITY DEFINER SET search_path = public;

CREATE TRIGGER trg_forum_tag_usage_count
  AFTER INSERT OR DELETE ON public.forum_post_tags
  FOR EACH ROW EXECUTE FUNCTION public.forum_update_tag_usage_count();

-- Generic updated_at trigger
CREATE OR REPLACE FUNCTION public.forum_set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
  NEW.updated_at = NOW();
  RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER trg_forum_posts_updated_at
  BEFORE UPDATE ON public.forum_posts
  FOR EACH ROW EXECUTE FUNCTION public.forum_set_updated_at();

CREATE TRIGGER trg_forum_comments_updated_at
  BEFORE UPDATE ON public.forum_comments
  FOR EACH ROW EXECUTE FUNCTION public.forum_set_updated_at();

-- ============================================================
-- 8. SUPABASE STORAGE BUCKET (run via dashboard or CLI)
-- ============================================================
-- INSERT INTO storage.buckets (id, name, public) VALUES ('forum-images', 'forum-images', true);
--
-- CREATE POLICY "Public read forum images" ON storage.objects
--   FOR SELECT USING (bucket_id = 'forum-images');
-- CREATE POLICY "Auth upload forum images" ON storage.objects
--   FOR INSERT WITH CHECK (bucket_id = 'forum-images' AND auth.uid() IS NOT NULL);
-- CREATE POLICY "Owners delete forum images" ON storage.objects
--   FOR DELETE USING (bucket_id = 'forum-images' AND auth.uid()::text = (storage.foldername(name))[1]);
