(() => {
    const form = document.querySelector('.draw-form');
    if (form) {
        form.addEventListener('submit', () => {
            const button = form.querySelector('button');
            button.disabled = true;
            button.querySelector('span').textContent = '正在揭晓你的队伍…';
        });
    }
})();
