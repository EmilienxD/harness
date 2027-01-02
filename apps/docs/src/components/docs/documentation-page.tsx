import Link from "next/link";
import Image from "next/image";
import { notFound } from "next/navigation";
import { ChevronLeft, ChevronRight, ExternalLink } from "lucide-react";
import { getArticle, getNavigation, getOrderedSlugs, providerLogos } from "@/content/docs.server";
import { homeCards, siteConfig } from "@/content/site";
import { slugHref } from "./content";
import { DocumentationShell } from "./documentation-shell";
import { ArticleSection, ResourceCards } from "./article-components";
import { BrandMark } from "./icons";
import { highlightArticleCode } from "./code-highlighting.server";

export async function DocumentationPage({ slug }: { slug: string }) {
  const sourceArticle = getArticle(slug);
  if (!sourceArticle) notFound();
  const article = await highlightArticleCode(sourceArticle);
  const ordered = getOrderedSlugs();
  const index = ordered.indexOf(slug);
  const previous = index > 0 ? getArticle(ordered[index - 1]) : undefined;
  const next = index >= 0 ? getArticle(ordered[index + 1]) : undefined;
  const meta = article.meta;
  return <DocumentationShell article={{ slug, title: article.title, group: article.group, sections: article.sections.map(({ id, title }) => ({ id, title })) }} navigation={getNavigation()} activeTab={article.tab}>
    <header className="article-header">
      <p className="article-eyebrow tool-group-label">{article.group}</p>
      <h1 id={article.titleId}>{article.title}</h1>
      {(meta || article.platforms.length > 0) && (
        <div className="article-meta-row">
          {meta && (
            <div className="tool-meta-badges" aria-label="Tool classification">
              <span className="tool-type-badge">
                <strong>{meta.kind}</strong>
                {meta.detail && <span className="tool-type-detail">{meta.detail}</span>}
              </span>
              {meta.external && (
                <span className="tool-type-badge tool-type-badge--external">
                  {meta.external.fork ? "External fork" : "External tool"}
                </span>
              )}
            </div>
          )}
          {article.platforms.length > 0 && (
            <div className="provider-logos" role="group" aria-label="Supported providers">
              {article.platforms.map(platform => (
                <span className="provider-logo" key={platform} title={platform}>
                  <Image
                    unoptimized
                    src={providerLogos[platform]}
                    alt={platform}
                    width={28}
                    height={28}
                    className={platform === "ChatGPT" || platform === "Grok Build" ? "provider-logo__monochrome" : undefined}
                  />
                </span>
              ))}
            </div>
          )}
        </div>
      )}
      {meta?.external && (
        <aside className="external-tool-banner" aria-label="External tool notice">
          <div className="external-tool-banner__copy">
            <strong>{meta.external.fork ? "External tool (local fork)" : "External tool"}</strong>
            <span>
              {meta.external.fork
                ? `Originally created by ${meta.external.creator} and adapted locally for Harness. Included in the catalogue for convenience, not originally authored by Harness.`
                : `Created by ${meta.external.creator}. Included in the Harness catalogue for convenience, not authored by Harness.`}
            </span>
          </div>
          <a className="external-tool-banner__link" href={meta.external.url} target="_blank" rel="noopener">
            Upstream source
            <ExternalLink size={13} aria-hidden="true" />
          </a>
        </aside>
      )}
    </header>
    <div className="article-body">{article.sections.map((section, index) => <ArticleSection section={section} key={section.id ?? index} />)}</div>
    {slug === "" && <ResourceCards cards={homeCards.map(card => ({ ...card, href: slugHref(card.path) }))} columns={2} />}
    <a className="edit-page" href={siteConfig.editBaseUrl + article.sourcePath} target="_blank" rel="noopener"><ExternalLink size={14} />Open in GitHub</a>
    <nav className="article-pagination" aria-label="Article pagination">{previous ? <Link href={previous.href}><ChevronLeft size={15} /><span>{previous.title}</span></Link> : <span />}{next && <Link href={next.href}><span>{next.title}</span><ChevronRight size={15} /></Link>}</nav>
    <footer className="article-footer"><Link href="/" aria-label="Harness documentation home"><BrandMark /><span>Harness <span className="footer-divider">/</span> Documentation</span></Link></footer>
  </DocumentationShell>;
}
