(() => {
    document.querySelectorAll('.copy-button').forEach(button => {
        const input = button.closest('.link-controls').querySelector('.link-field');
        button.addEventListener('click', async () => {
            let copied = false;
            try {
                await navigator.clipboard.writeText(input.value);
                copied = true;
            } catch (error) {
                input.focus();
                input.select();
                copied = document.execCommand('copy');
            }
            const original = button.textContent;
            button.textContent = copied ? '已复制' : '请手动复制';
            window.setTimeout(() => { button.textContent = original; }, 1600);
        });
    });
    const resetForm = document.querySelector('.reset-form');
    if (resetForm) {
        resetForm.addEventListener('submit', event => {
            if (!window.confirm('最后确认：永久删除当前活动及所有抽签结果？')) event.preventDefault();
        });
    }
})();
