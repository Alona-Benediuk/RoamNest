import { useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import Icon from '../common/Icon';
import './Cabinet.css';

const MONTHS = ['Січ.', 'Лют.', 'Бер.', 'Квіт.', 'Трав.', 'Черв.', 'Лип.', 'Серп.', 'Вер.', 'Жовт.', 'Лист.', 'Груд.'];
const DAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Нд'];
const COLORS = ['#7AD96B', '#F79AC9', '#7EC4F0', '#FFC151', '#B9A3F0', '#F2A65A'];

const toDate = (s) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };
const sameDay = (a, b) => a.toDateString() === b.toDateString();
const DAY = 86400000;
const pad = (n) => String(n).padStart(2, '0');
const dayKey = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;

// 6 тижнів по 7 днів, починаючи з понеділка
const buildWeeks = (year, month) => {
    const first = new Date(year, month, 1);
    const start = new Date(first);
    start.setDate(1 - ((first.getDay() + 6) % 7));
    return Array.from({ length: 6 }, (_, w) =>
        Array.from({ length: 7 }, (_, d) => new Date(start.getTime() + (w * 7 + d) * DAY)));
};

const mainImage = (p) => {
    const imgs = p.images || [];
    return (imgs.find((i) => i.is_main) || imgs[0])?.image_url || p.main_image || '';
};

// Календар власника: бронювання смугами, кожен об'єкт — свій колір
// aside — свій вміст правої колонки замість списку об'єктів (на сторінці житла — гості)
// режим керування (сторінка «Календар»): checked/onCheck — які об'єкти показувати,
// closed/onDayClick — закриті дати, headAction — кнопки зверху замість «Встановити дати»
const OwnerMonthCalendar = ({ properties, bookings, aside, checked, onCheck, closed, onDayClick, headAction }) => {
    const today = new Date();
    const [year, setYear] = useState(today.getFullYear());
    const [month, setMonth] = useState(today.getMonth());
    const [query, setQuery] = useState('');

    const colorOf = useMemo(() => {
        const map = {};
        properties.forEach((p, i) => { map[p.id] = COLORS[i % COLORS.length]; });
        return (id) => map[id] || COLORS[0];
    }, [properties]);

    const weeks = buildWeeks(year, month);

    const active = bookings.filter((b) => b.status !== 'CANCELLED' && b.check_in && b.check_out
        && (!checked || checked.includes(b.property_id)));

    // смуги для одного тижня: від дня заїзду до дня перед виїздом
    const barsFor = (week) => {
        const ws = week[0].getTime(), we = week[6].getTime();
        return active
            .map((b) => ({ b, s: toDate(b.check_in).getTime(), e: toDate(b.check_out).getTime() - DAY }))
            .filter(({ s, e }) => s <= we && e >= ws)
            .map(({ b, s, e }) => ({
                id: b.id,
                from: Math.round((Math.max(s, ws) - ws) / DAY),
                to: Math.round((Math.min(e, we) - ws) / DAY),
                color: colorOf(b.property_id),
                title: `${b.property_title || 'Бронювання'}: ${b.check_in} — ${b.check_out}`,
            }));
    };

    const shownMonths = [-3, -2, -1, 0, 1, 2, 3].map((o) => (month + o + 12) % 12);
    const legend = properties.filter((p) => (p.title || '').toLowerCase().includes(query.toLowerCase()));

    return (
        <div className="rn-cal">
            <div className="rn-cal__head">
                <span className="rn-cal__pill rn-cal__year">
                    <button type="button" onClick={() => setYear(year - 1)} aria-label="Попередній рік">‹</button>
                    {year}
                    <button type="button" onClick={() => setYear(year + 1)} aria-label="Наступний рік">›</button>
                </span>
                {headAction || <Link to="/owner/calendar" className="rn-cal__pill">Встановити дати</Link>}
                <label className="rn-cal__search">
                    <Icon name="search" size="16" />
                    <input placeholder="Пошук" value={query} onChange={(e) => setQuery(e.target.value)} />
                </label>
            </div>

            <div className="rn-cal__body">
                <div className="rn-cal__grid">
                    <div className="rn-cal__days">{DAYS.map((d) => <span key={d}>{d}</span>)}</div>
                    {weeks.map((week) => {
                        const bars = barsFor(week);
                        return (
                            <div className="rn-cal__week" key={week[0].toISOString()}>
                                {bars.map((bar, i) => (
                                    <span
                                        key={bar.id}
                                        className="rn-cal__bar"
                                        title={bar.title}
                                        style={{
                                            left: `calc(${bar.from} * 100% / 7)`,
                                            width: `calc(${bar.to - bar.from + 1} * 100% / 7)`,
                                            bottom: `${4 + i * 7}px`,
                                            background: bar.color,
                                        }}
                                    />
                                ))}
                                {week.map((d) => {
                                    const outside = d.getMonth() !== month;
                                    const past = d < new Date(today.getFullYear(), today.getMonth(), today.getDate());
                                    return (
                                        <button
                                            type="button"
                                            key={d.toISOString()}
                                            className={`rn-cal__day ${outside ? 'is-out' : ''} ${past && !outside ? 'is-past' : ''} ${sameDay(d, today) ? 'is-today' : ''} ${closed?.has(dayKey(d)) ? 'is-closed' : ''} ${onDayClick ? 'is-clickable' : ''}`}
                                            onClick={onDayClick ? () => onDayClick(dayKey(d)) : undefined}
                                            tabIndex={onDayClick ? 0 : -1}
                                        >
                                            {d.getDate()}
                                        </button>
                                    );
                                })}
                            </div>
                        );
                    })}
                </div>

                <div className="rn-cal__months" aria-label="Місяць">
                    {shownMonths.map((m, i) => (
                        <button
                            key={m}
                            type="button"
                            className={`rn-cal__month rn-cal__month--${Math.abs(i - 3)}`}
                            onClick={() => setMonth(m)}
                        >
                            {MONTHS[m]}
                        </button>
                    ))}
                </div>

                <div className="rn-cal__legend">
                    {onCheck && !aside && (
                        <button type="button" className="rn-cal__pill rn-cal__all" onClick={() => onCheck(checked.length === properties.length ? [] : properties.map((p) => p.id))}>
                            {checked.length === properties.length ? 'Зняти всі' : 'Обрати всі'}
                        </button>
                    )}
                    {aside || (legend.length ? legend.map((p) => (
                        <div className="rn-cal__item" key={p.id} style={{ '--c': colorOf(p.id) }}>
                            {mainImage(p) && <img src={mainImage(p)} alt="" />}
                            <div>
                                <b>{p.title}</b>
                                <span>{[p.city, p.country].filter(Boolean).join(', ')}</span>
                            </div>
                            {onCheck && (
                                <input
                                    type="checkbox"
                                    className="rn-cal__check"
                                    checked={checked.includes(p.id)}
                                    onChange={() => onCheck(checked.includes(p.id) ? checked.filter((x) => x !== p.id) : [...checked, p.id])}
                                    aria-label={`Показати ${p.title}`}
                                />
                            )}
                        </div>
                    )) : <p className="rn-cab-empty">Об’єктів не знайдено</p>)}
                </div>
            </div>
        </div>
    );
};

export default OwnerMonthCalendar;