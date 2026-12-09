(() => {
    const board = document.getElementById('board');
    const grid = document.getElementById('groups-grid');
    const status = document.getElementById('live-status');
    const progressNumber = document.getElementById('progress-number');
    const progressBar = document.getElementById('progress-bar');
    const commitment = document.getElementById('commitment');
    const auditLink = document.getElementById('audit-link');
    let previousSignature = '';
    const statusNames = { open: '抽签进行中', paused: '抽签已暂停', completed: '组队已完成' };

    function element(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
    }

    function renderGroups(groups) {
        const signature = JSON.stringify(groups);
        if (signature === previousSignature) return;
        previousSignature = signature;
        grid.replaceChildren();
        groups.forEach(group => {
            const card = element('article', `group-card group-${group.number}`);
            const header = element('header', 'group-card-header');
            header.append(
                element('span', 'group-number', `TEAM 0${group.number}`),
                element('h2', '', group.name)
            );
            const capacity = element('span', 'group-capacity');
            capacity.append(element('b', '', String(group.members.length)), document.createTextNode(` / ${group.size} 人`));
            header.append(capacity);
            const list = element('ul', 'member-list');
            group.members.forEach((member, index) => {
                const item = element('li', 'member-item');
                item.append(element('span', 'member-avatar', String(index + 1).padStart(2, '0')), element('span', 'member-name', member.name));
                list.append(item);
            });
            for (let index = group.members.length; index < group.size; index += 1) {
                const empty = element('li', 'empty-slot');
                empty.setAttribute('aria-hidden', 'true');
                list.append(empty);
            }
            card.append(header, list);
            grid.append(card);
        });
    }

    async function refresh() {
        try {
            const response = await fetch(board.dataset.apiUrl, { headers: { Accept: 'application/json' }, cache: 'no-store' });
            if (!response.ok) throw new Error('request failed');
            const data = await response.json();
            progressNumber.replaceChildren(document.createTextNode(String(data.drawn_count)), element('span', '', `/${data.total}`));
            progressBar.style.width = `${data.drawn_count / data.total * 100}%`;
            status.className = `live-status ${data.status}`;
            if (data.status === 'empty') {
                status.textContent = '等待活动创建';
                grid.replaceChildren();
                const empty = element('section', 'empty-event');
                empty.append(element('h2', '', '年会组队，即将开启'), element('p', '', '主持人创建活动后，这里将实时展示抽签进度。'));
                const link = element('a', '', '进入管理后台 →');
                link.href = '/admin';
                empty.append(link);
                grid.append(empty);
                commitment.textContent = '等待活动创建';
                auditLink.hidden = true;
                previousSignature = '';
                return;
            }
            status.replaceChildren(element('i'), document.createTextNode(statusNames[data.status] || data.status));
            commitment.textContent = data.commitment;
            commitment.title = data.commitment;
            auditLink.hidden = !data.audit_url;
            if (data.audit_url) auditLink.href = data.audit_url;
            renderGroups(data.groups);
        } catch (error) {
            status.textContent = '连接失败，正在重试';
            status.className = 'live-status paused';
        }
    }

    refresh();
    window.setInterval(refresh, 2000);
})();
