"use client";

import { useState } from "react";
import { ArrowRight, Download, Image as ImageIcon, Link2, ShieldCheck } from "lucide-react";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "");

const categories = [
  { name: "Reels", detail: "Download public Instagram Reels", icon: Download, id: "reels" },
  { name: "Photos & Carousels", detail: "Download public post images and carousel items", icon: ImageIcon, id: "photo" },
];

type MediaItem = { index: number; kind: "photo" | "video"; filename: string; extension: string; size_bytes: number; media_type: string };

type InspectResult = {
  valid: boolean;
  supported_platform: boolean;
  platform: string | null;
  status: string;
  message: string;
  content_type?: string;
  download_available?: boolean;
  media_download_available?: boolean;
};

export default function Home() {
  const [url, setUrl] = useState("");
  const [selectedCategory, setSelectedCategory] = useState("reels");
  const [notice, setNotice] = useState("");
  const [result, setResult] = useState<InspectResult | null>(null);
  const [isChecking, setIsChecking] = useState(false);
  const [isDownloading, setIsDownloading] = useState(false);
  const [downloadError, setDownloadError] = useState("");
  const [previewUrl, setPreviewUrl] = useState("");
  const [previewError, setPreviewError] = useState("");
  const [mediaToken, setMediaToken] = useState("");
  const [mediaItems, setMediaItems] = useState<MediaItem[]>([]);
  const [downloadingMediaIndex, setDownloadingMediaIndex] = useState<number | null>(null);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setNotice("");
    setResult(null);
    setPreviewUrl("");
    setPreviewError("");
    setDownloadError("");
    setMediaToken("");
    setMediaItems([]);
    const submittedUrl = url.trim();

    if (!submittedUrl) {
      setNotice("Paste a link to get started.");
      return;
    }

    try {
      const parsed = new URL(submittedUrl);
      if (!["http:", "https:"].includes(parsed.protocol) || !parsed.hostname) throw new Error("Invalid URL");
    } catch {
      setNotice("Please enter a valid link beginning with https://");
      return;
    }

    if (!API_BASE_URL) {
      setNotice("The link checker is not connected. Please try again later.");
      return;
    }

    setIsChecking(true);
    try {
      const response = await fetch(API_BASE_URL + "/api/v1/inspect", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: submittedUrl }),
      });
      const data = await response.json();
      if (!response.ok) {
        const detail = typeof data.detail === "string" ? data.detail : "Please check the link and try again.";
        throw new Error(detail);
      }
      const inspected = data as InspectResult;
      const expectedType = selectedCategory === "photo" ? "post" : "reel";
      if (inspected.platform === "Instagram" && inspected.content_type && inspected.content_type !== expectedType) {
        throw new Error(selectedCategory === "photo"
          ? "Photo & Carousel mode needs an Instagram /p/ post link."
          : "Reels mode needs an Instagram /reel/ link.");
      }
      setResult(inspected);

      if (
        inspected.platform === "Instagram" &&
        ["post", "reel", "igtv_video"].includes(inspected.content_type || "")
      ) {
        try {
          const previewResponse = await fetch(API_BASE_URL + "/api/v1/instagram/preview", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ url: submittedUrl }),
          });
          const previewData = await previewResponse.json();
          if (!previewResponse.ok) {
            throw new Error(typeof previewData.detail === "string" ? previewData.detail : "Preview unavailable.");
          }
          setPreviewUrl(typeof previewData.preview_url === "string" ? previewData.preview_url : "");
        } catch (previewFailure) {
          setPreviewError(previewFailure instanceof Error ? previewFailure.message : "Instagram preview is unavailable.");
        }
      }
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not reach Fetchly. Please try again.");
    } finally {
      setIsChecking(false);
    }
  }

  async function handleDownload() {
    const submittedUrl = url.trim();
    if (!API_BASE_URL || !submittedUrl) return;
    setIsDownloading(true);
    setDownloadError("");
    try {
      const response = await fetch(API_BASE_URL + "/api/v1/instagram/download", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: submittedUrl }),
      });
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(typeof data.detail === "string" ? data.detail : "Download could not be completed. Please try again.");
      }
      const fileBlob = await response.blob();
      if (!fileBlob.size) throw new Error("Instagram returned an empty video file.");
      const objectUrl = URL.createObjectURL(fileBlob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = "fetchly-instagram-reel.mp4";
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : "Download failed. Please try again.");
    } finally {
      setIsDownloading(false);
    }
  }

  async function handleMediaPrepare() {
    const submittedUrl = url.trim();
    if (!API_BASE_URL || !submittedUrl) return;
    setIsDownloading(true);
    setDownloadError("");
    setMediaItems([]);
    setMediaToken("");
    try {
      const response = await fetch(API_BASE_URL + "/api/v1/instagram/media-items", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: submittedUrl }),
      });
      const data = await response.json().catch(() => ({}));
      if (!response.ok) {
        throw new Error(typeof data.detail === "string" ? data.detail : "Photo or carousel items could not be prepared.");
      }
      if (!Array.isArray(data.items) || !data.items.length || typeof data.token !== "string") {
        throw new Error("Fetchly did not receive any downloadable media items.");
      }
      setMediaToken(data.token);
      setMediaItems(data.items as MediaItem[]);
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : "Media preparation failed. Please try again.");
    } finally {
      setIsDownloading(false);
    }
  }

  async function handleSingleMediaDownload(item: MediaItem) {
    if (!API_BASE_URL || !mediaToken) return;
    setDownloadingMediaIndex(item.index);
    setDownloadError("");
    try {
      const response = await fetch(
        API_BASE_URL + "/api/v1/instagram/media-items/" + mediaToken + "/" + item.index
      );
      if (!response.ok) {
        const data = await response.json().catch(() => ({}));
        throw new Error(typeof data.detail === "string" ? data.detail : "This media item could not be downloaded.");
      }
      const fileBlob = await response.blob();
      if (!fileBlob.size) throw new Error("Instagram returned an empty media file.");
      const objectUrl = URL.createObjectURL(fileBlob);
      const anchor = document.createElement("a");
      anchor.href = objectUrl;
      anchor.download = item.filename;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
    } catch (error) {
      setDownloadError(error instanceof Error ? error.message : "Media download failed. Please try again.");
    } finally {
      setDownloadingMediaIndex(null);
    }
  }

  return (
    <main>
      <header className="topbar">
        <a className="brand" href="/" aria-label="Fetchly home"><span className="brand-mark">F</span> fetchly<span className="brand-dot">.</span></a>
        <nav><a href="#categories">Discover more</a><a href="#how">How it works</a><a className="nav-cta" href="#faq">FAQs <ArrowRight size={15} /></a></nav>
      </header>

      <section className="hero">
        <div className="eyebrow"><span className="pulse" /> YOUR EVERYDAY MEDIA TOOL</div>
        <h1>Instagram Media<br /><span>Downloader</span></h1>
        <p className="hero-copy">Download public Instagram Reels, photos and carousel items that you own or have permission to use. Access can still depend on Instagram availability and rate limits.</p>
        <div className="hero-category-picker" aria-label="Choose media type">
          <span className="picker-label">CHOOSE MEDIA TYPE</span>
          <div className="hero-category-grid">
            {categories.map((item) => { const Icon = item.icon; return (
              <button type="button" key={item.id} className={`hero-category-option${selectedCategory === item.id ? " active" : ""}`} aria-pressed={selectedCategory === item.id} onClick={() => { setSelectedCategory(item.id); setMediaToken(""); setMediaItems([]); setDownloadError(""); }}>
                <Icon size={17} /><span>{item.name}</span>
              </button>
            ); })}
          </div>
        </div>
        <form className="url-box" onSubmit={handleSubmit}>
          <Link2 size={20} className="input-icon" />
          <input value={url} onChange={(e) => { setUrl(e.target.value); setNotice(""); setResult(null); setMediaToken(""); setMediaItems([]); setDownloadError(""); }} placeholder="Paste valid link here..." aria-label="Instagram media URL" />
          <button type="submit" disabled={isChecking}>{isChecking ? "Checking..." : "Find Media"} <ArrowRight size={17} /></button>
        </form>
        {notice && <p className="notice" role="status">{notice}</p>}
        {result && (
          <div className="result-panel" role="status">
            <strong>{result.platform ? result.platform + " link identified" : "Link checked"}</strong>
            {result.content_type && result.content_type !== "unknown" && <p>Detected type: <b>{result.content_type.replaceAll("_", " ")}</b></p>}
            <p>{result.message}</p>
            {result.download_available === false && result.media_download_available === false && result.supported_platform && <p className="availability">This content type is not included in the current MVP. Public Reels and /p/ posts are supported where Instagram permits anonymous access.</p>}
            {result.download_available && selectedCategory === "reels" && <button type="button" className="download-action" onClick={handleDownload} disabled={isDownloading}>{isDownloading ? "Preparing download..." : "Download Reel"} <Download size={17} /></button>}
            {result.media_download_available && selectedCategory === "photo" && !mediaItems.length && <button type="button" className="download-action" onClick={handleMediaPrepare} disabled={isDownloading}>{isDownloading ? "Preparing media..." : "Show Photos / Carousel Items"} <Download size={17} /></button>}
            {mediaItems.length > 0 && <div className="media-items-list" aria-live="polite">
              <p><b>{mediaItems.length} media item{mediaItems.length === 1 ? "" : "s"} ready</b> — download each item separately.</p>
              {mediaItems.map((item) => (
                <div className="media-item-row" key={item.index}>
                  <span><b>{item.kind === "video" ? "Video" : "Photo"} {item.index}</b><small>{item.extension} · {(item.size_bytes / (1024 * 1024)).toFixed(2)} MB</small></span>
                  <button type="button" className="download-action" onClick={() => handleSingleMediaDownload(item)} disabled={downloadingMediaIndex !== null}>
                    {downloadingMediaIndex === item.index ? "Downloading..." : "Download"} <Download size={16} />
                  </button>
                </div>
              ))}
            </div>}
            {downloadError && <p className="availability" role="alert">{downloadError}</p>}
            {previewError && <p className="availability">{previewError}</p>}
            {previewUrl && <div className="instagram-preview"><p><b>Official Instagram preview</b></p><iframe title="Instagram post preview" src={previewUrl} loading="lazy" allow="clipboard-write; encrypted-media; picture-in-picture; web-share" referrerPolicy="strict-origin-when-cross-origin" style={{ width: "100%", maxWidth: 540, height: 720, border: 0, borderRadius: 12, background: "#fff" }} /></div>}
          </div>
        )}
        <div className="trust-note"><ShieldCheck size={16} /> Use content you own or have permission to access.</div>
      </section>

      <section className="category-section" id="categories">
        <div className="section-heading"><div><span className="section-kicker">DISCOVER MORE</span><h2>Choose what you want to explore</h2></div><span className="coming-soon">MVP TOOLS</span></div>
        <div className="category-grid">
          {categories.map((item) => { const Icon = item.icon; return (
            <a className="category-card" href={"#"+item.id} key={item.id}>
              <span className="category-icon"><Icon size={21} /></span><span className="category-copy"><b>{item.name}</b><small>{item.detail}</small></span><ArrowRight className="category-arrow" size={17} />
            </a>
          ); })}
        </div>
      </section>

      <section className="content-section" id="how">
        <span className="section-kicker">HOW FETCHLY WORKS</span>
        <h2>Check a media link in three simple steps</h2>
        <div className="steps-grid">
          <article><span>01</span><h3>Copy the link</h3><p>Copy the URL of a public Instagram post, Reel, profile or other supported page that you are authorized to access.</p></article>
          <article><span>02</span><h3>Paste it on Fetchly</h3><p>Paste the link into the box above and select Find Media. Fetchly checks the link and identifies its content type.</p></article>
          <article><span>03</span><h3>See the result</h3><p>When a permitted media integration is available, supported content can be presented with clear next steps.</p></article>
        </div>
      </section>

      <section className="content-section info-section">
        <span className="section-kicker">MADE FOR CREATORS</span>
        <h2>One clean place for your media workflow</h2>
        <p>Fetchly is being built as a straightforward toolkit for working with media links and creator assets. The goal is to make common tasks easier without clutter, confusing steps or misleading download promises. Availability depends on the platform, the type of content and the permissions attached to it.</p>
      </section>

      <section className="content-section faq-section" id="faq">
        <span className="section-kicker">NEED TO KNOW</span>
        <h2>Frequently asked questions</h2>
        <details><summary>Is Fetchly's Instagram downloader fully available?</summary><p>Public Reels and /p/ posts have download options where the configured media service can access the content anonymously. Private content, Stories and Highlights are not supported; access may be limited by Instagram.</p></details>
        <details><summary>Which Instagram links can I check?</summary><p>The MVP supports public Instagram /reel/ and /p/ links. Recognition does not guarantee that media can be accessed or downloaded.</p></details>
        <details><summary>Can I use Fetchly for private accounts?</summary><p>No. Fetchly is not designed to bypass private account settings, login requirements or other platform restrictions.</p></details>
        <details><summary>Can I download any public Instagram content?</summary><p>Not necessarily. Public visibility alone does not grant download rights. Use content you own or have permission to use, and follow the platform's terms.</p></details>
      </section>

      <section className="category-notes" aria-label="Media tool information">
        {categories.map((item) => <article id={item.id} key={item.id}><h3>Instagram {item.name}</h3><p>{item.id === "reels" ? "Public video Reels can be submitted for download when Instagram allows anonymous access. Only download content you own or have permission to use." : `${item.detail}. Link recognition is available where supported; downloading this content type is not currently enabled.`}</p></article>)}
      </section>

      <footer id="about"><a className="brand footer-brand" href="/"><span className="brand-mark">F</span> fetchly<span className="brand-dot">.</span></a><span>All your media. One simple place.</span><a href="#faq">Help & FAQs</a><a href="mailto:hello@fetchly.in">Contact</a><span className="copyright">© {new Date().getFullYear()} Fetchly</span></footer>
    </main>
  );
}
