import asyncio
from playwright.async_api import async_playwright
from urllib.parse import urljoin, urlparse
import os
import json
from collections import deque
from byteplus_tos import ByteplusTOS
import tos

# Configuration
BASE_URL = "https://docs.byteplus.com/en/docs"
OUTPUT_DIR = "./byteplus_docs"
METADATA_FILE = f"{OUTPUT_DIR}/metadata.json"

# TOS Configuration
tos_client = ByteplusTOS(
    bucket_name="byteplus-website-markdown",
    endpoint="tos-ap-southeast-1.bytepluses.com", 
    region="ap-southeast-1"
)

def load_metadata():
    if os.path.exists(METADATA_FILE):
        with open(METADATA_FILE, 'r') as f:
            return json.load(f)
    return {"visited": [], "queue": []}

def save_metadata(metadata):
    with open(METADATA_FILE, 'w') as f:
        json.dump(metadata, f, indent=2)

async def extract_links(page):
    return await page.evaluate('''
        () => {
            const links = Array.from(document.querySelectorAll('a[href]'));
            return [...new Set(links.map(link => link.href).filter(href => 
                href.includes('docs.byteplus.com/en/docs') && 
                !href.includes('#') && 
                href !== window.location.href
            ))];
        }
    ''')

async def scrape_page(page, url):
    await page.goto(url, timeout=60000)
    
    # Wait for SPA content to load
    await page.wait_for_timeout(1000)  # Wait for SPA to render content
    
    # Extract links first (before removing elements)
    links = await extract_links(page)
    
    title = await page.title()
    
    # Try to use Copy Markdown button if available
    menu_button = await page.query_selector('div[class="toolbar-K2zE"]')
    if menu_button:
        await menu_button.click()
        await page.wait_for_timeout(1000)
        
        copy_button = await page.query_selector('div[role="menuitem"]:has-text("Copy Markdown")')
        if copy_button:
            # Intercept clipboard write to capture content
            try:
                content = await asyncio.wait_for(
                    page.evaluate('''
                        () => {
                            return new Promise((resolve) => {
                                const originalWriteText = navigator.clipboard.writeText;
                                let resolved = false;
                                
                                navigator.clipboard.writeText = function(text) {
                                    if (!resolved) {
                                        resolved = true;
                                        resolve(text);
                                    }
                                    return Promise.resolve();
                                };
                                
                                const buttons = Array.from(document.querySelectorAll('div[role="menuitem"]'));
                                const copyMarkdownButton = buttons.find(btn => btn.textContent.includes('Copy Markdown'));
                                
                                if (copyMarkdownButton) {
                                    copyMarkdownButton.click();
                                    
                                    // Fallback after timeout
                                    setTimeout(() => {
                                        if (!resolved) {
                                            const copyTextButton = buttons.find(btn => btn.textContent.includes('Copy Text'));
                                            if (copyTextButton) {
                                                copyTextButton.click();
                                            }
                                        }
                                    }, 2000);
                                  
                                    if (!resolved){
                                        const copyTextButton = buttons.find(btn => btn.textContent.includes('Copy Text'));
                                        if (copyTextButton) copyTextButton.click();
                                    }
                                }
                                
                                // Force resolve after 5 seconds to prevent hanging
                                setTimeout(() => {
                                    if (!resolved) {
                                        resolved = true;
                                        resolve('Content extraction failed');
                                    }
                                }, 5000);
                            });
                        }
                    '''),
                    timeout=10.0
                )
            except Exception as e:
                print(f"Copy button failed: {e}")
                content = "Copy failed - manual extraction needed"
    else:
        return links

    # Save content to TOS
    safe_name = urlparse(url).path.strip("/").replace("/", "_") or "index"
    object_key = f"docs/{safe_name}.md"
    
    markdown_content = f"---\nurl: {url}\ntitle: {title}\n---\n\n{content}"
    tos_client.upload_object(object_key, markdown_content)
    
    return links

async def worker(browser, visited, queue, lock):
    context = await browser.new_context(permissions=['clipboard-read', 'clipboard-write'])
    page = await context.new_page()
    
    while True:
        async with lock:
            if not queue:
                break
            url = queue.popleft()
            if url in visited:
                continue
            visited.add(url)
        
        print(f"Crawling: {url}")
        
        try:
            new_links = await scrape_page(page, url)
            
            # Add new links to queue
            async with lock:
                for link in new_links:
                    if (link not in visited and link not in queue and 
                        link.startswith('https://docs.byteplus.com/en/docs/')):
                        queue.append(link)
                
                # Save progress periodically
                if len(visited) % 10 == 0:
                    metadata = {"visited": list(visited), "queue": list(queue)}
                    save_metadata(metadata)
                    print(f"Progress: Queue: {len(queue)}, Visited: {len(visited)}")
                    
        except Exception as e:
            print(f"Error crawling {url}: {e}")
    
    await context.close()

async def crawl_docs():
    if not os.path.exists(OUTPUT_DIR):
        os.makedirs(OUTPUT_DIR)
    
    metadata = load_metadata()
    visited = set(metadata["visited"])
    queue = deque(metadata["queue"] if metadata["queue"] else [BASE_URL])
    
    lock = asyncio.Lock()  # Protect shared data
    
    async with async_playwright() as p:
        browser = await p.chromium.launch()
        
        # Create 10 worker tasks
        workers = [worker(browser, visited, queue, lock) for _ in range(10)]
        await asyncio.gather(*workers)
        
        # Final save
        metadata = {"visited": list(visited), "queue": list(queue)}
        save_metadata(metadata)
        
        await browser.close()
        print(f"Crawling complete! Visited {len(visited)} pages.")

if __name__ == "__main__":
    asyncio.run(crawl_docs())