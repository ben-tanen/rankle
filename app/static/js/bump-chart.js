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

    // filter: show top K items + items near the boundary
    const k = Math.min(totalItems, Math.max(10, Math.floor(totalItems / 4)));
    const latestRanks = {};
    data.forEach(d => {
        const last = d.ranks[d.ranks.length - 1];
        latestRanks[d.item_id] = last.rank;
    });

    const filtered = data.filter(d => {
        const rank = latestRanks[d.item_id];
        return rank <= k + 5; // top K plus 5 buffer items
    });

    // dimensions
    const margin = { top: 30, right: 140, bottom: 40, left: 50 };
    const width = Math.max(600, container.clientWidth) - margin.left - margin.right;
    const height = Math.max(400, Math.min(filtered.length * 20, 600));

    const svg = d3.select(selector)
        .append('svg')
        .attr('width', width + margin.left + margin.right)
        .attr('height', height + margin.top + margin.bottom)
        .append('g')
        .attr('transform', `translate(${margin.left},${margin.top})`);

    // scales
    const x = d3.scaleLinear()
        .domain([0, maxMatchup])
        .range([0, width]);

    const maxRank = d3.max(filtered, d => d3.max(d.ranks, r => r.rank));
    const y = d3.scaleLinear()
        .domain([1, Math.min(maxRank, k + 10)])
        .range([0, height]);

    // color scale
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
        .attr('x', width / 2)
        .attr('y', height + 35)
        .attr('text-anchor', 'middle')
        .attr('class', 'axis-label')
        .text('Matchup #');

    svg.append('text')
        .attr('transform', 'rotate(-90)')
        .attr('x', -height / 2)
        .attr('y', -35)
        .attr('text-anchor', 'middle')
        .attr('class', 'axis-label')
        .text('Rank');

    // top-K boundary line
    svg.append('line')
        .attr('x1', 0)
        .attr('x2', width)
        .attr('y1', y(k))
        .attr('y2', y(k))
        .attr('class', 'boundary-line');

    svg.append('text')
        .attr('x', width + 5)
        .attr('y', y(k) + 4)
        .attr('class', 'boundary-label')
        .text(`Top ${k}`);

    // line generator
    const line = d3.line()
        .x(d => x(d.matchup_num))
        .y(d => y(d.rank))
        .curve(d3.curveMonotoneX);

    // draw lines
    const lines = svg.selectAll('.item-line')
        .data(filtered)
        .enter()
        .append('g')
        .attr('class', 'item-line-group');

    lines.append('path')
        .attr('d', d => line(d.ranks))
        .attr('fill', 'none')
        .attr('stroke', (d, i) => color(i))
        .attr('stroke-width', 2)
        .attr('opacity', 0.7)
        .attr('class', 'item-line');

    // end labels
    lines.append('text')
        .attr('x', d => x(d.ranks[d.ranks.length - 1].matchup_num) + 8)
        .attr('y', d => y(d.ranks[d.ranks.length - 1].rank) + 4)
        .text(d => `#${latestRanks[d.item_id]} ${d.name}`)
        .attr('class', 'line-label')
        .attr('fill', (d, i) => color(i));

    // tooltip on hover
    const tooltip = d3.select(selector)
        .append('div')
        .attr('class', 'chart-tooltip')
        .style('display', 'none');

    lines.selectAll('.item-line')
        .on('mouseover', function(event, d) {
            d3.select(this).attr('stroke-width', 4).attr('opacity', 1);
            const latest = d.ranks[d.ranks.length - 1];
            tooltip.style('display', 'block')
                .html(`<strong>${d.name}</strong><br>Rank: #${latestRanks[d.item_id]}<br>Score: ${latest.mu} &plusmn; ${latest.sigma}`);
        })
        .on('mousemove', function(event) {
            tooltip
                .style('left', (event.offsetX + 15) + 'px')
                .style('top', (event.offsetY - 10) + 'px');
        })
        .on('mouseout', function() {
            d3.select(this).attr('stroke-width', 2).attr('opacity', 0.7);
            tooltip.style('display', 'none');
        });
}
