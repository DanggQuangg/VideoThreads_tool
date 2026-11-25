({code, scroll = false}) => {
    const cardSelector = '[data-pressable-container], article, [role="article"]';
    const pageletSelector = '[data-pagelet^="threads_post_page_"]';
    const urlPattern = /^\/@([^/]+)\/post\/([\w-]+)(?:\/|$)/;
    const profilePattern = /^\/@[^/]+\/?$/;
    const follows = (node, reference) =>
        Boolean(reference.compareDocumentPosition(node) & Node.DOCUMENT_POSITION_FOLLOWING);
    const ownNodes = (card, selector) => [...card.querySelectorAll(selector)]
        .filter(node => node.closest(cardSelector) === card);
    const trim = node => (node?.innerText || node?.textContent || '').trim();
    const links = [...document.querySelectorAll('a[href*="/post/"] time')]
        .map(time => {
            const link = time.closest('a');
            return {time, link, card: link.closest(cardSelector), match: link.pathname.match(urlPattern)};
        })
        .filter(item => item.match && item.card && item.card.getClientRects().length);
    const main = links.find(item => item.match[2] === code);
    const threadItems = main && main.card.closest(pageletSelector)
        ? links.filter(item => item.card.closest(pageletSelector))
        : links.filter(item => !item.card.closest('[data-pagelet*="related_posts"], aside'));
    const seen = new Set();
    const candidates = threadItems.filter(item => {
        if (seen.has(item.match[2])) return false;
        seen.add(item.match[2]);
        return !main || item === main || follows(item.card, main.card);
    });

    if (scroll) {
        const target = threadItems.at(-1)?.card || main?.card;
        if (target) {
            target.scrollIntoView({block: 'end'});
            const bounds = target.getBoundingClientRect();
            return {x: Math.round(bounds.left + bounds.width / 2), y: Math.max(
                0, Math.min(innerHeight - 1, Math.round(bounds.bottom - 12))
            )};
        }
        window.scrollBy(0, innerHeight);
        return null;
    }

    function readCard({time, link, card, match}) {
        const buttons = ownNodes(card, '[role="button"], button');
        const metrics = {};
        const names = {like: 'likes', unlike: 'likes', comment: 'replies', reply: 'replies',
                       repost: 'reposts', share: 'shares', quote: 'quotes',
                       'thích': 'likes', 'bỏ thích': 'likes', 'bình luận': 'replies', 'trả lời': 'replies',
                       'đăng lại': 'reposts', 'chia sẻ': 'shares', 'trích dẫn': 'quotes'};
        const actionPattern = /^(like|unlike|comment|reply|repost|share|quote|thích|bỏ thích|bình luận|trả lời|đăng lại|chia sẻ|trích dẫn)(?=$|[^\p{L}])/iu;
        let firstAction;
        for (const button of buttons) {
            const icon = button.querySelector('svg[title], svg[aria-label], svg > title');
            const title = icon?.getAttribute('title') || icon?.getAttribute('aria-label') || trim(icon);
            const label = button.getAttribute('aria-label') || title;
            const kind = names[label.trim().toLowerCase().match(actionPattern)?.[0]];
            if (!kind) continue;
            firstAction ||= button;
            const value = trim(button).replace(actionPattern, '').trim();
            const hint = label.match(/\d[\d,.]*(?:\s*(?:tr|tỷ|[kmbn]))?/iu)?.[0] || value;
            if (hint) metrics[kind] = hint;
            // A visible like/reply control without a counter generally signifies zero on reply cards.
            else if (kind === 'likes' && match[2] !== code) metrics[kind] = '0';
        }
        const profile = ownNodes(card, 'a[href^="/@"]').find(anchor =>
            profilePattern.test(anchor.pathname) && follows(time, anchor) && trim(anchor));
        const avatar = ownNodes(card, 'img').find(img =>
            /profile picture|avatar/i.test(img.alt || '') || (follows(time, img) && img.width <= 96));
        const textNodes = ownNodes(card, '[dir="auto"], [data-testid="post-content"]')
            .filter(node => follows(node, time) && (!firstAction || follows(firstAction, node))
                && !node.closest('button,[role="button"],time')
                && node.getClientRects().length && trim(node)
                && !/^(?:translate|see more|show more|read more|xem bản dịch|xem thêm|đọc thêm)$/i.test(trim(node)));
        const text = textNodes.filter(node => !textNodes.some(parent => parent !== node && parent.contains(node)))
            .map(trim).join('\n');
        const images = ownNodes(card, 'img').filter(img => img !== avatar && follows(img, time)
            && (!firstAction || follows(firstAction, img)) && Math.max(img.width, img.height, img.naturalWidth) > 96
            && !/profile picture|avatar|emoji/i.test(img.alt || '')
            && img.getClientRects().length).map(img => img.currentSrc || img.src).filter(Boolean);
        return {
            code: match[2], url: link.href, username: decodeURIComponent(match[1]),
            name: profile && trim(profile), avatar: avatar && (avatar.currentSrc || avatar.src),
            created_at: time.dateTime || time.getAttribute('title'), text, images: [...new Set(images)],
            metrics
        };
    }

    const comments = [];
    const groups = new Set();
    for (const item of candidates) {
        if (item === main) continue;
        let group = item.card;
        const pagelet = item.card.closest(pageletSelector);
        for (let node = item.card; node && node !== pagelet && node !== document.body; node = node.parentElement) {
            if (node.hasAttribute('data-virtualized')) group = node;
        }
        if (groups.has(group)) continue;
        groups.add(group);
        comments.push(readCard(item));
    }

    const meta = property => document.querySelector('meta[property="' + property + '"]')?.content || '';
    const hierarchy = document.querySelector('[aria-label="Column title"]')?.parentElement?.parentElement;
    const viewText = hierarchy && trim(hierarchy).match(/([\d,.]+(?:\s*(?:tr|tỷ|[kmbn]))?)\s+(?:views\b|lượt xem)/iu);
    const post = main && readCard(main);
    if (post && viewText) post.metrics.views = viewText[1];
    return {post, comments, meta: {
        title: meta('og:title'), description: meta('og:description'), url: meta('og:url'), image: meta('og:image')
    }};
}
