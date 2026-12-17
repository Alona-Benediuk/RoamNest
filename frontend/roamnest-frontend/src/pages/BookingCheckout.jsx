import { useEffect, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import { useAuth } from '../hooks/useAuth';
import { createBooking } from '../api/bookings';
import { getProfile } from '../api/profile';
import { getPropertyReviews } from '../api/reviews';
import { getPaymentMethods, addPaymentMethod } from '../api/cabinet';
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
        ['Максимальна кількість гостей', `${maxGuests} ${plural(maxGuests, 'особа', 'особи', 'осіб')}`],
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
    const { property, roomId, checkIn, checkOut, guests } = location.state || {};

    const unit = property?.rental_units?.find((u) => u.id === roomId);
    const maxGuests = unit?.max_guests || 1;
    const guestCount = Math.min(Math.max(1, parseInt(guests, 10) || 1), maxGuests);

    const [form, setForm] = useState({
        firstName: user?.first_name || '', lastName: user?.last_name || '', phone: '',
        cardName: '', cardNumber: '', cardExpiry: '', cardCvv: '',
        billPhone: '', billAddress: '', billCity: '', billZip: '',
    });
    const [savedCard, setSavedCard] = useState(null);   // збережена картка користувача
    const [useSaved, setUseSaved] = useState(true);
    const [reviews, setReviews] = useState([]);
    const [promo, setPromo] = useState('');
    const [promoMsg, setPromoMsg] = useState('');
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');
    const [done, setDone] = useState(null);             // створене бронювання

    useEffect(() => {
        if (!property) return;
        getProfile().then((p) => setForm((f) => ({
            ...f,
            firstName: f.firstName || p.first_name || p.user?.first_name || '',
            lastName: f.lastName || p.last_name || p.user?.last_name || '',
            phone: f.phone || p.phone || p.profile?.phone || '',
            billPhone: f.billPhone || p.phone || p.profile?.phone || '',
            billAddress: f.billAddress || p.address || p.profile?.address || '',
        }))).catch(() => {});
        getPaymentMethods().then((d) => {
            const cards = asList(d);
            setSavedCard(cards.find((c) => c.is_default) || cards[0] || null);
        }).catch(() => {});
        getPropertyReviews(property.id).then((d) => setReviews(asList(d))).catch(() => {});
    }, [property]);

    const nights = checkIn && checkOut
        ? Math.max(1, Math.round((parseDate(checkOut) - parseDate(checkIn)) / DAY))
        : 1;

    // якщо на сторінку зайшли не з картки житла — повертаємо на головну
    if (!property || !unit) return <Navigate to="/" replace />;

    const set = (key) => (e) => setForm((f) => ({ ...f, [key]: e.target.value }));
    const price = Number(unit.price_per_night) || 0;
    const total = price * nights;
    const inDate = parseDate(checkIn);
    const outDate = parseDate(checkOut);
    const freeUntil = new Date(inDate.getTime() - DAY); // повне повернення — до дня заїзду
    const avg = reviews.length
        ? Number((reviews.reduce((s, r) => s + Number(r.overall_rating || 0), 0) / reviews.length).toFixed(1))
        : null;
    const rules = policyRules(property.policy, maxGuests);
    const payWithSaved = savedCard && useSaved;

    // маски для картки
    const onCardNumber = (e) => setForm((f) => ({ ...f, cardNumber: onlyDigits(e.target.value).slice(0, 19).replace(/(.{4})/g, '$1 ').trim() }));
    const onExpiry = (e) => {
        const v = onlyDigits(e.target.value).slice(0, 4);
        setForm((f) => ({ ...f, cardExpiry: v.length > 2 ? `${v.slice(0, 2)}/${v.slice(2)}` : v }));
    };

    const validate = () => {
        if (!form.firstName.trim() || !form.lastName.trim()) return 'Вкажіть ім’я та прізвище.';
        if (onlyDigits(form.phone).length < 9) return 'Вкажіть номер телефону.';
        if (!payWithSaved) {
            if (!form.cardName.trim()) return 'Вкажіть ім’я власника картки.';
            if (onlyDigits(form.cardNumber).length < 13) return 'Перевірте номер картки.';
            if (!/^\d{2}\/\d{2}$/.test(form.cardExpiry)) return 'Термін дії картки — у форматі ММ/РР.';
            if (form.cardCvv.length < 3) return 'Вкажіть CVV.';
        }
        return '';
    };

    const submit = async (e) => {
        e.preventDefault();
        const problem = validate();
        if (problem) { setError(problem); return; }
        setSaving(true);
        setError('');
        try {
            // нова картка: бекенд перевіряє її (імітація) і зберігає без номера та CVV
            if (!payWithSaved) {
                const [mm, yy] = form.cardExpiry.split('/');
                const card = await addPaymentMethod({
                    cardholder_name: form.cardName.trim(),
                    card_number: onlyDigits(form.cardNumber),
                    cvv: form.cardCvv,
                    expiry_month: Number(mm),
                    expiry_year: 2000 + Number(yy),
                });
                setSavedCard(card);
                setUseSaved(true);
            }
            const booking = await createBooking({
                rental_unit: unit.id,
                check_in: checkIn,
                check_out: checkOut,
                guests: guestCount,
                contact_name: `${form.firstName.trim()} ${form.lastName.trim()}`,
                contact_phone: form.phone.trim(),
                contact_email: user?.email || '',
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
                        Він підтвердить його протягом 48 годин — лише тоді з картки буде списано оплату.
                        Стежте за статусом у кабінеті.
                    </p>
                    <div className="rn-done__card">
                        <dl>
                            <dt>Об’єкт:</dt><dd>{done.property_title || property.title}</dd>
                            <dt>Дати:</dt><dd>{fmtShort(inDate)} – {fmtShort(outDate)} {outDate.getFullYear()} ({nights} {plural(nights, 'ніч', 'ночі', 'ночей')})</dd>
                            <dt>Гості:</dt><dd>{done.guests || guestCount} {plural(done.guests || guestCount, 'дорослий', 'дорослих', 'дорослих')}</dd>
                        </dl>
                        <div className="rn-done__sum">До сплати: <b>{money(done.total_price ?? total)}</b></div>
                    </div>
                    <Link to="/profile" className="rn-done__primary">Перейти до моїх бронювань</Link>
                    <button type="button" className="rn-done__secondary" disabled title="Чат з власником скоро з’явиться">
                        Написати власнику
                    </button>
                </div>
            </div>
        );
    }

    /* ================= Сторінка бронювання ================= */
    return (
        <form className="rn-co" onSubmit={submit} noValidate>
            {/* смуга «Повернення коштів» */}
            <div className="rn-co-refund" aria-label="Умови повернення коштів">
                <h2>Повернення коштів</h2>
                <div className="rn-co-refund__line">
                    <span className="rn-co-refund__pt" style={{ left: '55%' }}>
                        <i>до {fmtShort(freeUntil)}</i>
                        <small>Повне повернення</small>
                    </span>
                    <span className="rn-co-refund__pt" style={{ left: '86%' }}>
                        <i>Заїзд</i>
                        <small>Повернення відсутнє</small>
                    </span>
                </div>
            </div>

            <button type="button" className="rn-co-back" onClick={() => navigate(-1)}>
                <span aria-hidden="true">↰</span> Назад
            </button>

            <div className="rn-co__grid">
                {/* ---------- ліва колонка ---------- */}
                <div className="rn-co__left">
                    <section>
                        <h2 className="rn-co-h2">Хто бронює</h2>
                        <Field label="Ім’я" value={form.firstName} onChange={set('firstName')} placeholder="Олександр" autoComplete="given-name" />
                        <Field label="Прізвище" value={form.lastName} onChange={set('lastName')} placeholder="Шевченко" autoComplete="family-name" />
                        <Field label="Телефон" value={form.phone} onChange={set('phone')} placeholder="+380 XX XXX XX XX" type="tel" autoComplete="tel" />
                    </section>

                    <section>
                        <h2 className="rn-co-h2">Оплата</h2>
                        {savedCard && (
                            <div className="rn-co-saved">
                                <label>
                                    <input type="radio" checked={useSaved} onChange={() => setUseSaved(true)} />
                                    <i /> {savedCard.brand} •••• {savedCard.last4}
                                </label>
                                <label>
                                    <input type="radio" checked={!useSaved} onChange={() => setUseSaved(false)} />
                                    <i /> Інша картка
                                </label>
                            </div>
                        )}
                        {!payWithSaved && (
                            <>
                                <Field label="Ім’я та прізвище" value={form.cardName} onChange={set('cardName')} placeholder="Як на картці" autoComplete="cc-name" />
                                <Field label="Номер картки" value={form.cardNumber} onChange={onCardNumber} placeholder="XXXX XXXX XXXX XXXX" inputMode="numeric" autoComplete="cc-number" />
                                <div className="rn-co-row">
                                    <Field label="Термін дії" value={form.cardExpiry} onChange={onExpiry} placeholder="ММ/РР" inputMode="numeric" autoComplete="cc-exp" />
                                    <Field label="Код безпеки" value={form.cardCvv} onChange={(e) => setForm((f) => ({ ...f, cardCvv: onlyDigits(e.target.value).slice(0, 4) }))} placeholder="CVV" inputMode="numeric" type="password" autoComplete="cc-csc" />
                                </div>
                            </>
                        )}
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
                        <Icon name="bird" size="30" /> {saving ? 'Бронюємо…' : 'Забронювати'}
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
                                <p>Заїзд:<br />{fmtLong(inDate)},<br />{hhmm(property.policy?.check_in_time, '14:00')}</p>
                                <p>Виїзд:<br />{fmtLong(outDate)},<br />{hhmm(property.policy?.check_out_time, '11:00')}</p>
                                <span>{nights} {plural(nights, 'ніч', 'ночі', 'ночей')}, {guestCount} {plural(guestCount, 'гість', 'гості', 'гостей')}</span>
                            </div>
                        </div>
                    </div>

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
                                <Link to="/profile">Мої бронювання</Link>
                                <Link to="/my-reviews">Мої відгуки</Link>
                            </span>
                        </div>
                    </div>
                </aside>
            </div>
        </form>
    );
};

export default BookingCheckout;