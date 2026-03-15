function renderBumpChart(data, selector) {
    const container = document.querySelector(selector);
    if (!container) return;
    container.innerHTML = '';

    const hint = document.getElementById('chart-hint');
    if (hint) hint.style.display = 'none';

    const totalItems = data.length;
    const maxMatchup = d3.max(data, d => d3.max(d.ranks, r => r.matchup_num));

    if (maxMatchup < 1) {
        container.innerHTML = '<p class="chart-empty">Need at least 1 matchup for the chart.</p>';
        return;
    }

    // K = top 25% or at least 10
    const k = Math.min(totalItems, Math.max(10, Math.floor(totalItems / 4)));

    const latestRanks = {};
    data.forEach(d => {
        const last = d.ranks[d.ranks.length - 1];
        latestRanks[d.item_id] = last.rank;
    });

    // defaults
    const defaultLabeled = Math.min(10, totalItems);
    const defaultVisible = Math.min(k + 10, totalItems);

    // controls
    const controls = document.createElement('div');
    controls.className = 'bump-chart-controls';
    controls.innerHTML = `
        <label>Labeled: <input type="number" id="bump-labeled" min="5" max="${k}" value="${defaultLabeled}"></label>
        <label>Visible: <input type="number" id="bump-visible" min="${k}" max="${totalItems}" value="${defaultVisible}"></label>
    `;
    container.appendChild(controls);

    // chart container (separate from controls so redraws don't nuke controls)
    const chartDiv = document.createElement('div');
    chartDiv.id = 'bump-chart-svg';
    chartDiv.style.position = 'relative';
    container.appendChild(chartDiv);

    // explanatory note
    const note = document.createElement('p');
    note.className = 'chart-hint';
    note.style.display = 'block';
    note.textContent = `Showing the top ${defaultVisible} of ${totalItems} items by current rank. `
        + `Top ${defaultLabeled} are colored and labeled. `
        + `K = ${k} (top 25% of items, minimum 10).`;
    note.id = 'bump-chart-note';
    container.appendChild(note);

    function draw(numLabeled, numVisible) {
        chartDiv.innerHTML = '';

        const filtered = data
            .filter(d => latestRanks[d.item_id] <= numVisible)
            .sort((a, b) => latestRanks[a.item_id] - latestRanks[b.item_id]);

        const margin = { top: 20, right: 180, bottom: 40, left: 50 };
        const width = Math.max(600, container.clientWidth) - margin.left - margin.right;
        const height = Math.max(400, Math.min(filtered.length * 20, 600));

        const svg = d3.select(chartDiv)
            .append('svg')
            .attr('width', width + margin.left + margin.right)
            .attr('height', height + margin.top + margin.bottom)
            .append('g')
            .attr('transform', `translate(${margin.left},${margin.top})`);

        // scales
        const x = d3.scaleLinear().domain([0, maxMatchup]).range([0, width]);
        const maxRank = d3.max(filtered, d => d3.max(d.ranks, r => r.rank));
        const y = d3.scaleLinear().domain([1, Math.min(maxRank, numVisible + 3)]).range([0, height]);

        // color scale (only for labeled items)
        const color = d3.scaleOrdinal(d3.schemeTableau10);

        // axes
        svg.append('g')
            .attr('transform', `translate(0,${height})`)
            .call(d3.axisBottom(x).ticks(Math.min(maxMatchup, 10)).tickFormat(d3.format('d')))
            .attr('class', 'axis');

        svg.append('g')
            .call(d3.axisLeft(y).ticks(Math.min(maxRank, 20)).tickFormat(d3.format('d')))
            .attr('class', 'axis');

        // axis labels
        svg.append('text')
            .attr('x', width / 2).attr('y', height + 35)
            .attr('text-anchor', 'middle').attr('class', 'axis-label')
            .text('Matchup #');

        svg.append('text')
            .attr('transform', 'rotate(-90)')
            .attr('x', -height / 2).attr('y', -35)
            .attr('text-anchor', 'middle').attr('class', 'axis-label')
            .text('Rank');

        // line generator
        const line = d3.line()
            .x(d => x(d.matchup_num))
            .y(d => y(d.rank))
            .curve(d3.curveMonotoneX);

        // draw lines
        const lines = svg.selectAll('.item-line-group')
            .data(filtered)
            .enter()
            .append('g')
            .attr('class', 'item-line-group');

        lines.append('path')
            .attr('d', d => line(d.ranks))
            .attr('fill', 'none')
            .attr('stroke', d => latestRanks[d.item_id] <= numLabeled ? color(latestRanks[d.item_id] - 1) : 'var(--text-muted)')
            .attr('stroke-width', d => latestRanks[d.item_id] <= numLabeled ? 3 : 2)
            .attr('opacity', d => latestRanks[d.item_id] <= numLabeled ? 0.7 : 0.2)
            .attr('class', 'item-line');

        // end labels (only for labeled items)
        lines.filter(d => latestRanks[d.item_id] <= numLabeled)
            .append('text')
            .attr('x', d => x(d.ranks[d.ranks.length - 1].matchup_num) + 8)
            .attr('y', d => y(d.ranks[d.ranks.length - 1].rank) + 4)
            .text(d => `#${latestRanks[d.item_id]} ${d.name}`)
            .attr('class', 'line-label')
            .attr('fill', d => color(latestRanks[d.item_id] - 1));

        // tooltip on hover (all lines)
        const tooltip = d3.select(chartDiv)
            .append('div')
            .attr('class', 'chart-tooltip')
            .style('display', 'none');

        lines.selectAll('.item-line')
            .on('mouseover', function(event, d) {
                const isLabeled = latestRanks[d.item_id] <= numLabeled;
                d3.select(this).attr('stroke-width', 5).attr('opacity', 1);
                if (!isLabeled) d3.select(this).attr('stroke', 'var(--text)');
                const latest = d.ranks[d.ranks.length - 1];
                tooltip.style('display', 'block')
                    .html(`<strong>${d.name}</strong><br>Rank: #${latestRanks[d.item_id]}<br>Score: ${latest.mu} &plusmn; ${latest.sigma}`);
            })
            .on('mousemove', function(event) {
                tooltip
                    .style('left', (event.offsetX + 15) + 'px')
                    .style('top', (event.offsetY - 10) + 'px');
            })
            .on('mouseout', function(event, d) {
                const isLabeled = latestRanks[d.item_id] <= numLabeled;
                d3.select(this)
                    .attr('stroke-width', isLabeled ? 3 : 2)
                    .attr('opacity', isLabeled ? 0.7 : 0.2)
                    .attr('stroke', isLabeled ? color(latestRanks[d.item_id] - 1) : 'var(--text-muted)');
                tooltip.style('display', 'none');
            });

        // update note
        const noteEl = document.getElementById('bump-chart-note');
        if (noteEl) {
            noteEl.textContent = `Showing the top ${numVisible} of ${totalItems} items by current rank. `
                + `Top ${numLabeled} are colored and labeled. `
                + `K = ${k} (top 25% of items, minimum 10).`;
        }
    }

    // initial draw
    draw(defaultLabeled, defaultVisible);

    // wire up controls
    document.getElementById('bump-labeled').addEventListener('change', function() {
        draw(parseInt(this.value), parseInt(document.getElementById('bump-visible').value));
    });
    document.getElementById('bump-visible').addEventListener('change', function() {
        draw(parseInt(document.getElementById('bump-labeled').value), parseInt(this.value));
    });
}
