import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useAuth } from '../../hooks/useAuth';
import { getOwnerProperties, getOwnerBookings } from '../../api/owner';
import { getOwnerPayouts } from '../../api/finance';
import { asList, mainImage } from '../../components/cabinet/useCabinetData';
import './OwnerAnalytics.css';

const COLORS = ['#7AD96B', '#F79AC9', '#7EC4F0', '#FFC151'];
const DAY = 86400000;

const num = (v) => Number(v) || 0;
const money = (v) => `$${Math.round(num(v)).toLocaleString('uk-UA')}`;
const date = (s) => (s ? new Date(s).toLocaleDateString('uk-UA') : '—');
const dm = (s) => (s ? s.slice(0, 10).split('-').reverse().slice(0, 2).join('.') : '');
const yr = (s) => (s ? s.slice(0, 4) : '');
const payoutDate = (p) => p.paid_at || p.scheduled_at || p.created_at;

const toDate = (s) => { const [y, m, d] = s.split('-').map(Number); return new Date(y, m - 1, d); };

// скільки ночей у поточному місяці зайнято бронюваннями
const busyNightsThisMonth = (bookings) => {
    const now = new Date();
    const start = new Date(now.getFullYear(), now.getMonth(), 1).getTime();
    const end = new Date(now.getFullYear(), now.getMonth() + 1, 1).getTime();
    const nights = new Set();
    bookings.forEach((b) => {
        if (b.status === 'CANCELLED' || !b.check_in || !b.check_out) return;
        for (let t = toDate(b.check_in).getTime(); t < toDate(b.check_out).getTime(); t += DAY) {
            if (t >= start && t < end) nights.add(t);
        }
    });
    return nights.size;
};

const DatePills = ({ from, to }) => (
    <span className="rn-an-dates">
        <span>{dm(from)}<small>.{yr(from)}</small></span><i /><span>{dm(to)}<small>.{yr(to)}</small></span>
    </span>
);

const PeriodSelect = ({ years, value, onChange }) => (
    <label className="rn-an-period">
        <select value={value} onChange={(e) => onChange(e.target.value)} aria-label="Період">
            {years.map((y) => <option key={y} value={y}>За {y} рік</option>)}
            <option value="all">За весь час</option>
        </select>
    </label>
);

const OwnerAnalytics = () => {
    const { user } = useAuth();
    const navigate = useNavigate();
    const [properties, setProperties] = useState([]);
    const [bookings, setBookings] = useState([]);
    const [payouts, setPayouts] = useState([]);
    const [period, setPeriod] = useState(String(new Date().getFullYear()));

    useEffect(() => {
        if (!user) return;
        getOwnerProperties(user.id).then((d) => setProperties(asList(d))).catch(() => {});
        getOwnerBookings(user.id).then((d) => setBookings(asList(d))).catch(() => {});
        getOwnerPayouts().then((d) => setPayouts(asList(d))).catch(() => {});
    }, [user]);

    const byTitle = useMemo(() => Object.fromEntries(properties.map((p) => [p.title, p])), [properties]);

    // роки, за які є виплати, + поточний
    const years = useMemo(() => {
        const set = new Set([String(new Date().getFullYear()), ...payouts.map((p) => yr(payoutDate(p)))]);
        return [...set].filter(Boolean).sort().reverse();
    }, [payouts]);

    const counted = payouts.filter((p) => p.status !== 'CANCELLED' && (period === 'all' || yr(payoutDate(p)) === period));
    const totals = counted.reduce((t, p) => ({
        gross: t.gross + num(p.gross_amount),
        commission: t.commission + num(p.commission_amount),
        taxes: t.taxes + num(p.taxes_amount),
    }), { gross: 0, commission: 0, taxes: 0 });

    const expected = payouts.filter((p) => p.status === 'EXPECTED');
    const history = payouts.filter((p) => p.status !== 'EXPECTED');

    // заробіток за поточний місяць по кожному об'єкту
    const now = new Date();
    const monthKey = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
    const daysInMonth = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
    const earnedThisMonth = (title) => payouts
        .filter((p) => p.status !== 'CANCELLED' && p.property_title === title && (payoutDate(p) || '').startsWith(monthKey))
        .reduce((s, p) => s + num(p.net_amount), 0);

    return (
        <div className="rn-an">
            <div className="rn-an__top">
                <button type="button" className="rn-an__back" onClick={() => navigate(-1)}>
                    <span aria-hidden="true">↰</span> Назад
                </button>
                <nav className="rn-an__crumbs">
                    <Link to="/">Головна</Link>\<Link to="/owner/dashboard">Кабінет</Link>\<span>Аналітика та фінанси</span>
                </nav>
                <h1 className="rn-an__heading">Аналітика та фінанси</h1>
            </div>

            {/* ---------- Верхній ряд ---------- */}
            <div className="rn-an__row rn-an__row--top">
                <section className="rn-an-card rn-an-expected">
                    <h2 className="rn-an-card__title">Очікувані виплати</h2>
                    {expected.length ? expected.map((p, i) => {
                        const place = byTitle[p.property_title];
                        return (
                            <div className="rn-an-expected__item" key={p.id}>
                                <div className="rn-an-strip" style={{ '--c': COLORS[i % COLORS.length] }}>
                                    {mainImage(place) && <img src={mainImage(place)} alt="" />}
                                    <div>
                                        <b>{p.property_title}</b>
                                        <span>{[place?.city, place?.country].filter(Boolean).join(', ')}</span>
                                    </div>
                                    <em>{date(p.scheduled_at)}</em>
                                </div>
                                <div className="rn-an-leader">
                                    <DatePills from={p.check_in} to={p.check_out} />
                                    <span className="rn-an-leader__dots" />
                                    <strong>{money(p.net_amount)}</strong>
                                </div>
                            </div>
                        );
                    }) : <p className="rn-an-empty">Очікуваних виплат немає.</p>}
                </section>

                <section className="rn-an-card rn-an-total">
                    <h2 className="rn-an-card__title">Загальний дохід</h2>
                    <PeriodSelect years={years} value={period} onChange={setPeriod} />
                    <p className="rn-an-total__sum">{money(totals.gross - totals.taxes)}</p>
                    <span className="rn-an-total__note">Без податків</span>
                </section>

                <section className="rn-an-card rn-an-fees">
                    <PeriodSelect years={years} value={period} onChange={setPeriod} />
                    <div className="rn-an-fees__row">
                        <h3>Комісія RoamNest (3%)</h3>
                        <strong>{money(totals.commission)}</strong>
                    </div>
                    <div className="rn-an-fees__row">
                        <h3>Утримані податки та збори</h3>
                        <strong>{money(totals.taxes)}</strong>
                    </div>
                </section>
            </div>

            {/* ---------- Нижній ряд ---------- */}
            <div className="rn-an__row rn-an__row--bottom">
                <section className="rn-an-card rn-an-objects">
                    <h2 className="rn-an-card__title rn-an-card__title--bar">Мої об’єкти</h2>
                    {properties.length ? (
                        <div className="rn-an-objects__grid">
                            {properties.map((p) => {
                                const own = bookings.filter((b) => b.property_id === p.id);
                                const busy = busyNightsThisMonth(own);
                                const prices = (p.rental_units || []).map((u) => num(u.price_per_night)).filter(Boolean);
                                return (
                                    <article className="rn-an-obj" key={p.id}>
                                        <div className="rn-an-obj__img"><img src={mainImage(p)} alt="" /></div>
                                        <div className="rn-an-obj__body">
                                            <Link to={`/properties/${p.id}`} className="rn-an-obj__title">{p.title}</Link>
                                            <p className="rn-an-obj__city">{[p.city, p.country].filter(Boolean).join(', ')}</p>
                                            <div className="rn-an-obj__stats">
                                                <div className="rn-an-stat">
                                                    <span>Заробіток за місяць</span>
                                                    <b>{money(earnedThisMonth(p.title))}</b>
                                                </div>
                                                <div className="rn-an-stat">
                                                    <span>Зайнятість за місяць</span>
                                                    <b><small>({busy} з {daysInMonth} днів)</small> {Math.round((busy / daysInMonth) * 100)}%</b>
                                                </div>
                                                <div className="rn-an-stat">
                                                    <span>Ціна за ніч</span>
                                                    <b>{prices.length ? money(Math.min(...prices)) : '—'}</b>
                                                </div>
                                                <Link to="/owner/calendar" className="rn-an-obj__cal">Календар</Link>
                                            </div>
                                        </div>
                                    </article>
                                );
                            })}
                        </div>
                    ) : <p className="rn-an-empty">У вас поки немає об’єктів.</p>}
                </section>

                <section className="rn-an-card rn-an-history">
                    <h2 className="rn-an-card__title rn-an-card__title--bar">Історія виплат</h2>
                    {history.length ? history.map((p) => {
                        const place = byTitle[p.property_title];
                        const deducted = num(p.commission_amount) + num(p.taxes_amount);
                        return (
                            <div className={`rn-an-hist ${p.status === 'CANCELLED' ? 'is-cancelled' : ''}`} key={p.id}>
                                <div className="rn-an-strip" style={{ '--c': p.status === 'CANCELLED' ? '#D9D9D9' : COLORS[0] }}>
                                    {mainImage(place) && <img src={mainImage(place)} alt="" />}
                                    <div>
                                        <b>{p.property_title}</b>
                                        <span>{[place?.city, place?.country].filter(Boolean).join(', ')}</span>
                                    </div>
                                </div>
                                <p className="rn-an-hist__meta">{p.rental_unit_title} · {dm(p.check_in)}–{dm(p.check_out)}.{yr(p.check_out)}</p>
                                <div className="rn-an-leader rn-an-leader--small">
                                    <strong>{p.status === 'CANCELLED' ? 'Скасовано' : `+${money(p.net_amount)}`}</strong>
                                    <span className="rn-an-leader__dots" />
                                    <span>{date(payoutDate(p))}</span>
                                </div>
                                {deducted > 0 && p.status !== 'CANCELLED' && (
                                    <p className="rn-an-hist__minus">-{money(deducted)} (комісія та податки)</p>
                                )}
                            </div>
                        );
                    }) : <p className="rn-an-empty">Виплат ще не було.</p>}
                </section>
            </div>
        </div>
    );
};

export default OwnerAnalytics;