// Tiny helpers for building the page. All text goes in through textContent, never innerHTML,
// so a patient's message can't inject HTML or scripts into the chat or the admin page.
export function el(tag, props = {}, ...children) {
    const node = document.createElement(tag);
    if (props.className)
        node.className = props.className;
    if (props.text !== undefined)
        node.textContent = props.text;
    if (props.dir)
        node.dir = props.dir;
    if (props.title)
        node.title = props.title;
    for (const child of children) {
        if (child !== null && child !== undefined)
            node.append(child);
    }
    return node;
}
export function byId(id) {
    const node = document.getElementById(id);
    if (!node)
        throw new Error(`Missing element #${id}`);
    return node;
}
