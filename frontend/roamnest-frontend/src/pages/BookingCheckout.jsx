import { useEffect, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';
import { createBooking } from '../api/bookings';
import { getProfile } from '../api/profile';
import { getPropertyReviews } from '../api/reviews';
import { getCards } from '../api/payment';
import { getPropertyById } from '../api/properties';
import CardModal from '../components/cabinet/CardModal';
import { asList, mainImage } from '../components/cabinet/useCabinetData';
import Icon from '../components/common/Icon';
import LogoMark from '../components/common/LogoMark';
import placeholder from '../assets/property-placeholder.jpg';
import './BookingCheckout.css';

/* ---------- допоміжне ---------- */
const DAY = 24 * 60 * 60 * 1000;
const parseDate = (s) => new Date(`${s}T00:00:00`);
const fmtLong = (d) => d.toLocaleDateString('uk-UA', { weekday: 'short', day: 'numeric', month: 'short', year: 'numeric' });
const fmtShort = (d) => d.toLocaleDateString('uk-UA', { day: 'numeric', month: 'short' });
const money = (n) => `$${Math.round(Number(n) || 0).toLocaleString('uk-UA')}`;
const hhmm = (t, fallback) => (t ? String(t).slice(0, 5) : fallback);
const plural = (n, one, few, many) => {
    const m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return one;
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
    return many;
};
const onlyDigits = (s) => s.replace(/\D/g, '');

// бежеве поле з підписом усередині (як у макеті)
const Field = ({ label, className = '', ...props }) => (
    <label className={`rn-co-field ${className}`}>
        <span>{label}</span>
        <input {...props} />
    </label>
);

// правила проживання з policy житла
const policyRules = (policy, maxGuests) => {
    if (!policy) return [];
    const yesNo = (v) => (v ? 'дозволено' : 'заборонено');
    const rules = [
        ['Мінімальний вік для оренди', `${policy.minimum_age ?? 18} років`],
        ...(maxGuests ? [['Максимальна кількість гостей', `${maxGuests} ${plural(maxGuests, 'особа', 'особи', 'осіб')}`]] : []),
        ['Проживання з тваринами', yesNo(policy.pets_allowed)],
        ['Проживання з дітьми', policy.children_allowed
            ? `дозволено для дітей віком від ${policy.children_min_age ?? 0} до ${policy.children_max_age ?? 17} років`
            : 'заборонено'],
        ['Куріння', policy.smoking_allowed ? 'дозволено' : 'заборонено всередині приміщення'],
    ];
    // інструкції щодо виїзду приходять списком {title, description}
    const steps = (policy.checkout_instructions || []).map((x) => x.title).filter(Boolean);
    if (steps.length) rules.push(['Інструкції щодо виїзду', steps.join('; ')]);
    return rules;
};

// зрозуміла помилка від сервера
const humanError = (d, status) => {
    if (status === 403) return 'Бронювати можуть лише гості. Увійдіть в акаунт «Гість».';
    if (!d) return 'Не вдалося створити бронювання. Перевірте, чи запущений бекенд.';
    const text = typeof d === 'string' ? d : Object.values(d).flat().join(' ');
    if (/available|overlap|недоступ/i.test(text)) return 'На ці дати житло вже зайняте. Оберіть інші дати.';
    if (/past|минул/i.test(text)) return 'Дата заїзду не може бути в минулому.';
    if (/guests|capacity|місткість/i.test(text)) return 'Забагато гостей для цього номера.';
    if (/card|cvv|expir/i.test(text)) return 'Перевірте дані картки: номер, термін дії та CVV.';
    return `Помилка: ${text}`;
};

/* ================================================================== */

const BookingCheckout = () => {
    const location = useLocation();
    const navigate = useNavigate();
    const { user } = useAuth();
    const state = location.state || {};
    const propertyId = state.propertyId ?? state.property_id ?? state.property?.id;
    const [property, setProperty] = useState(null);
    const [loading, setLoading] = useState(true);
    const [roomId, setRoomId] = useState(state.rental_unit_id ?? state.rentalUnitId ?? state.rental_unit ?? state.roomId);
    const [checkIn, setCheckIn] = useState(state.check_in || state.checkIn || '');
    const [checkOut, setCheckOut] = useState(state.check_out || state.checkOut || '');
    const [guests, setGuests] = useState(state.guests ?? 2);
    const guestCount = Number(guests);
    const units = property?.rental_units || [];
    const unit = roomId == null ? units[0] : units.find((u) => String(u.id) === String(roomId));
    const maxGuests = property?.property_type === 'HOSTEL' ? null : unit?.max_guests;

    const [form, setForm] = useState({
        firstName: user?.first_name || '', lastName: user?.last_name || '', phone: '',
        email: user?.email || '', requests: '',
        billPhone: '', billAddress: '', billCity: '', billZip: '',
    });
    const [savedCard, setSavedCard] = useState(null);   // збережена картка користувача
    const [manageCards, setManageCards] = useState(false);
    const [reviews, setReviews] = useState([]);
    const [promo, setPromo] = useState('');
    const [promoMsg, setPromoMsg] = useState('');
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');
    const [done, setDone] = useState(null);             // створене бронювання

    useEffect(() => {
        if (!propertyId) return;
        let active = true;
        getPropertyById(propertyId)
            .then((data) => { if (active) setProperty(data); })
            .catch(() => { if (active) setError('Не вдалося завантажити житло.'); })
            .finally(() => { if (active) setLoading(false); });
        return () => { active = false; };
    }, [propertyId]);

    useEffect(() => {
        if (manageCards) return;
        let active = true;
        getCards().then((cards) => {
            const primary = cards.find((c) => (c.is_default || c.is_primary) &&
                (c.is_verified || String(c.status).toUpperCase() === 'VERIFIED'));
            if (active) setSavedCard(primary || null);
        }).catch(() => { if (active) setSavedCard(null); });
        return () => { active = false; };
    }, [manageCards]);

    useEffect(() => {
        if (!property) return;
        getProfile().then((p) => setForm((f) => ({
            ...f,
            email: f.email || p.email || p.user?.email || '',
            firstName: f.firstName || p.first_name || p.user?.first_name || '',
            lastName: f.lastName || p.last_name || p.user?.last_name || '',
            phone: f.phone || p.phone || p.profile?.phone || '',
            billPhone: f.billPhone || p.phone || p.profile?.phone || '',
            billAddress: f.billAddress || p.address || p.profile?.address || '',
        }))).catch(() => {});
        getPropertyReviews(property.id).then((d) => setReviews(asList(d))).catch(() => {});
    }, [property]);

    if (!propertyId) return <Navigate to="/search" replace />;
    if (loading) return <div className="loader">Завантаження...</div>;
    if (!property || !unit) return <p role="alert">{error || 'Номер недоступний.'} <Link to={`/properties/${propertyId}`}>До житла</Link></p>;

    const nights = checkIn && checkOut ? Math.max(0, Math.round((parseDate(checkOut) - parseDate(checkIn)) / DAY)) : 0;
    const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
    const price = Number(unit.price_per_night) || 0;
    const total = price * nights;
    const inDate = parseDate(checkIn);
    const outDate = parseDate(checkOut);
    const now = new Date();
    const today = new Date(now.getTime() - now.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
    const avg = reviews.length
        ? Number((reviews.reduce((s, r) => s + Number(r.overall_rating || 0), 0) / reviews.length).toFixed(1))
        : null;
    const rules = policyRules(property.policy, maxGuests);

    const validate = () => {
        if (!form.firstName.trim() || !form.lastName.trim()) return 'Вкажіть імʼя та прізвище.';
        if (onlyDigits(form.phone).length < 9) return 'Вкажіть номер телефону.';
        if (!/^\S+@\S+\.\S+$/.test(form.email.trim())) return 'Перевірте електронну адресу.';
        if (!nights || checkIn < today) return 'Оберіть коректні дати заїзду та виїзду.';
        if (!Number.isInteger(guestCount) || guestCount < 1 || (maxGuests && guestCount > maxGuests)) return 'Перевірте кількість гостей.';
        if (!savedCard) return 'Оберіть основну верифіковану картку.';
        return '';
    };

    const submit = async (e) => {
        e.preventDefault();
        const problem = validate();
        if (problem) { setError(problem); return; }
        setSaving(true);
        setError('');
        try {
            const booking = await createBooking({
                rental_unit: unit.id,
                check_in: checkIn,
                check_out: checkOut,
                guests: guestCount,
                contact_name: `${form.firstName.trim()} ${form.lastName.trim()}`,
                contact_phone: form.phone.trim(),
                contact_email: form.email.trim(),
                special_requests: form.requests.trim(),
            });
            setDone(booking);
            window.scrollTo(0, 0);
        } catch (err) {
            setError(humanError(err.response?.data, err.response?.status));
        } finally {
            setSaving(false);
        }
    };

    /* ================= Екран після бронювання ================= */
    if (done) {
        return (
            <div className="rn-done">
                <div className="rn-done__box">
                    <h1>Гніздечко звите, час вирушати в дорогу!</h1>
                    <p>
                        Бронювання <b>#RN-{done.id}</b> створено й надіслано власнику.
                        Власник має 48 годин на підтвердження. Тестове списання відбудеться після підтвердження.
                        Стежте за статусом у кабінеті.
                    </p>
                    <div className="rn-done__card">
                        <dl>
                            <dt>Обʼєкт:</dt><dd>{done.property_title || property.title}</dd>
                            <dt>Дати:</dt><dd>{fmtShort(inDate)} - {fmtShort(outDate)} {outDate.getFullYear()} ({nights} {plural(nights, 'ніч', 'ночі', 'ночей')})</dd>
                            <dt>Гості:</dt><dd>{done.guests || guestCount} {plural(done.guests || guestCount, 'дорослий', 'дорослих', 'дорослих')}</dd>
                        </dl>
                        <div className="rn-done__sum">До сплати: <b>{money(done.total_price ?? total)}</b></div>
                    </div>
                    <Link to="/trips" className="rn-done__primary">Перейти до моїх бронювань</Link>
                    <button type="button" className="rn-done__secondary" disabled title="Чат з власником скоро зʼявиться">
                        Написати власнику
                    </button>
                </div>
            </div>
        );
    }

    /* ================= Сторінка бронювання ================= */
    return (
        <>
            {manageCards && <CardModal onClose={() => setManageCards(false)} />}
            <form className="rn-co" onSubmit={submit} noValidate>
                {/* смуга «Повернення коштів» */}
                <div className="rn-co-refund" aria-label="Умови повернення коштів">
                    <h2>Повернення коштів</h2>
                    <div className="rn-co-refund__line">
                        <span className="rn-co-refund__pt" style={{ left: '35%' }}>
                            <i>Запит</i>
                            <small>Без списання</small>
                        </span>
                        <span className="rn-co-refund__pt" style={{ left: '79%' }}>
                            <i>Підтверджено</i>
                            <small>Можна скасувати</small>
                        </span>
                    </div>
                </div>

                <button type="button" className="rn-co-back" onClick={() => navigate(-1)}>
                    Назад
                </button>

                <div className="rn-co__grid">
                    {/* ---------- ліва колонка ---------- */}
                    <div className="rn-co__left">
                        <section>
                            <h2 className="rn-co-h2">Хто бронює</h2>
                            <Field label="Імʼя" value={form.firstName} onChange={set('firstName')} placeholder="Олександр" autoComplete="given-name" />
                            <Field label="Прізвище" value={form.lastName} onChange={set('lastName')} placeholder="Шевченко" autoComplete="family-name" />
                            <Field label="Телефон" value={form.phone} onChange={set('phone')} placeholder="+380 XX XXX XX XX" type="tel" autoComplete="tel" />
                            <Field label="Електронна адреса" type="email" value={form.email} onChange={set('email')} autoComplete="email" />
                            <Field label="Особливі побажання" value={form.requests} onChange={set('requests')} />
                        </section>

                        <section>
                            <h2 className="rn-co-h2">Оплата</h2>
                            <div className="rn-co-saved">
                                {savedCard ? <span>{savedCard.brand} •••• {savedCard.last4}</span> : <span>Потрібна основна верифікована картка.</span>}
                                <button type="button" className="rn-co-activate" onClick={() => {
                                    setSavedCard(null);
                                    setError('');
                                    setManageCards(true);
                                }}>Керувати картками</button>
                            </div>
                        </section>

                        <section>
                            <h2 className="rn-co-h2">Платіжна адреса</h2>
                            <Field label="Телефон" value={form.billPhone} onChange={set('billPhone')} placeholder="+380 XX XXX XX XX" type="tel" />
                            <Field label="Адреса" value={form.billAddress} onChange={set('billAddress')} placeholder="Вулиця, будинок" autoComplete="street-address" />
                            <Field label="Місто" value={form.billCity} onChange={set('billCity')} placeholder="Київ" autoComplete="address-level2" />
                            <Field label="Індекс платіжної адреси" value={form.billZip} onChange={set('billZip')} placeholder="01001" autoComplete="postal-code" />
                        </section>

                        {rules.length > 0 && (
                            <section>
                                <h2 className="rn-co-h2">Правила проживання</h2>
                                <ul className="rn-co-rules">
                                    {rules.map(([k, v]) => <li key={k}><b>{k}:</b> {v}</li>)}
                                </ul>
                            </section>
                        )}

                        <p className="rn-co-terms">
                            Натискаючи кнопку нижче, я підтверджую, що ознайомився(-лася) та приймаю{' '}
                            <a href="#privacy">Положення про конфіденційність</a>, правила дому, інструкції щодо виїзду,
                            договір оренди та <a href="#terms">Умови надання послуг</a>.
                        </p>
                        {error && <p className="rn-co-error" role="alert">{error}</p>}
                        <button type="submit" className="rn-co-submit" disabled={saving}>
                            <Icon name="bird" size="30" /> {saving ? 'Бронюємо...' : 'Забронювати'}
                        </button>
                    </div>

                    {/* ---------- права колонка ---------- */}
                    <aside className="rn-co__right">
                        <div className="rn-co-place">
                            <div className="rn-co-place__main">
                                <img src={mainImage(property) || placeholder} alt="" />
                                <h3>{property.title}</h3>
                                <p>{[property.city, property.country].filter(Boolean).join(', ')}</p>
                            </div>
                            <div className="rn-co-place__side">
                                {avg && (
                                    <>
                                        <span className="rn-co-score"><b>{avg}</b>/10</span>
                                        <span className="rn-co-reviews">({reviews.length}) {plural(reviews.length, 'відгук', 'відгуки', 'відгуків')}</span>
                                    </>
                                )}
                                <div className="rn-co-dates">
                                    <p>Заїзд:<br />{checkIn && fmtLong(inDate)},<br />{hhmm(property.policy?.check_in_time, '14:00')}</p>
                                    <p>Виїзд:<br />{checkOut && fmtLong(outDate)},<br />{hhmm(property.policy?.check_out_time, '11:00')}</p>
                                    <span>{nights} {plural(nights, 'ніч', 'ночі', 'ночей')}, {guestCount} {plural(guestCount, 'гість', 'гості', 'гостей')}</span>
                                </div>
                            </div>
                        </div>

                        <section>
                            <h3>Деталі бронювання</h3>
                            {units.length > 1 && (
                                <label className="rn-co-field">
                                    <span>Тип розміщення</span>
                                    <select value={unit.id} onChange={(e) => setRoomId(e.target.value)}>
                                        {units.map((u) => <option key={u.id} value={u.id}>{u.title}</option>)}
                                    </select>
                                </label>
                            )}
                            <Field label="Заїзд" type="date" min={today} value={checkIn} onChange={(e) => setCheckIn(e.target.value)} />
                            <Field label="Виїзд" type="date" min={checkIn || today} value={checkOut} onChange={(e) => setCheckOut(e.target.value)} />
                            <Field label="Гостей" type="number" min="1" max={maxGuests ?? undefined} value={guests} onChange={(e) => setGuests(e.target.value)} />
                        </section>

                        <div className="rn-co-cost">
                            <h3>Деталізація вартості</h3>
                            <div className="rn-co-cost__row rn-co-cost__row--big">
                                <span>{money(price)} &nbsp;x {nights} {plural(nights, 'ніч', 'ночі', 'ночей')}</span>
                                <span>{money(total)}</span>
                            </div>
                            <div className="rn-co-cost__row">
                                <span>Знижка</span><span>немає</span>
                            </div>
                            <label className="rn-co-promo">
                                <span>Промокод</span>
                                <input value={promo} onChange={(e) => { setPromo(e.target.value); setPromoMsg(''); }} placeholder="XXXXXXX" />
                            </label>
                            <button type="button" className="rn-co-activate" onClick={() => setPromoMsg(promo.trim() ? 'Промокод не знайдено.' : 'Введіть промокод.')}>
                                Активувати
                            </button>
                            {promoMsg && <small className="rn-co-promo-msg">{promoMsg}</small>}
                            <div className="rn-co-cost__row rn-co-cost__row--top">
                                <span>Сума без урахування податків</span><span>{money(total)}</span>
                            </div>
                            <div className="rn-co-cost__row">
                                <span>Ставка податку</span><span>включено</span>
                            </div>
                            <div className="rn-co-cost__total">
                                <span>Разом</span><span>{money(total)}</span>
                            </div>
                            <small className="rn-co-cost__note">З вас поки не стягуватиметься плата</small>
                        </div>

                        <div className="rn-co-manage">
                            <LogoMark size={44} />
                            <div>
                                <b>Керуйте своїм бронюванням швидше</b>
                                <span>
                                    <Link to="/trips">Мої бронювання</Link>
                                    <Link to="/my-reviews">Мої відгуки</Link>
                                </span>
                            </div>
                        </div>
                    </aside>
                </div>
            </form>
        </>
    );
};

export default BookingCheckout;