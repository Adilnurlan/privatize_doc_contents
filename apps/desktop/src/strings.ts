// Interface text, in one place. Russian for now.

export const t = {
  appName: "Privacy Engine",
  nav: {
    dashboard: "Главная",
    review: "Проверка",
    export: "Экспорт",
    settings: "Настройки",
    soon: "скоро",
  },
  engine: {
    starting: "Движок запускается…",
    ready: "Движок работает",
    stopped: (code: number) => `Движок остановился (код ${code})`,
    unavailable: "Движок недоступен",
    offline: "Офлайн: сеть заблокирована",
    online: "Сетевая защита не подтверждена",
    version: (v: string) => `Версия движка ${v}`,
  },
  dashboard: {
    title: "Главная",
    lead:
      "Документы обрабатываются только на этом компьютере. Автоматическое обнаружение " +
      "никогда не бывает полным: проверяйте результат перед отправкой.",
    formats: "Форматы",
    types: "Категории по умолчанию",
    stoppedHint:
      "Проверьте, что порт 8765 свободен и что в папке проекта выполнен `uv sync`, " +
      "затем перезапустите приложение.",
  },
  upload: {
    title: "Документы",
    drop: "Перетащите файлы сюда",
    dropActive: "Отпустите, чтобы начать анализ",
    or: "или",
    choose: "Выбрать файлы",
    dialogTitle: "Выберите документы",
    filterName: "Документы",
    formats: "PDF, DOCX, XLSX, CSV, TXT",
    waitEngine: "Дождитесь запуска движка.",
    session:
      "Список хранится только до закрытия приложения; документы не сохраняются на диск.",
    empty: "Документов пока нет.",
  },
  document: {
    stage: {
      queued: "В очереди",
      starting: "Начало",
      reading: "Чтение файла",
      loading_models: "Загрузка моделей",
      detecting: "Поиск чувствительных данных",
      exporting: "Экспорт",
      verifying: "Проверка результата",
      writing: "Запись файла",
      done: "Готово",
    },
    found: (n: number) => `Найдено: ${n}`,
    nothingFound:
      "Ничего не найдено. Это не значит, что в документе нет чувствительных данных.",
    pending: (n: number) => `ждут проверки: ${n}`,
    suggestions: (n: number) => `предположения: ${n}`,
    warnings: (n: number) => `Предупреждения: ${n}`,
    blocking: "есть содержимое, которое нельзя проверить",
    review: "Перейти к проверке",
    remove: "Убрать",
    failed: "Не удалось обработать",
  },
  review: {
    title: "Проверка",
    document: "Документ",
    noDocument: "Добавьте документ на главной и дождитесь конца анализа.",
    notReady: "Документ ещё не готов к проверке.",
    notice:
      "Автоматическое обнаружение может пропустить данные. Прочитайте текст и отметьте " +
      "пропущенное вручную: без вашей проверки документ не считается обезличенным.",
    counts: {
      pending: "ждут проверки",
      approved: "будут заменены",
      rejected: "отклонены",
      suggestions: "предположения",
    },
    tabs: { found: "Найденное", suggestions: "Предположения" },
    suggestionsHint:
      "Предположения языковой модели, например организации без правовой формы. Они " +
      "остаются в документе как есть, пока вы их не подтвердите.",
    allTypes: "Все категории",
    allStatuses: "Все статусы",
    status: {
      pending: "Ждёт проверки",
      approved: "Будет заменено",
      rejected: "Отклонено",
    },
    approve: "Заменять",
    approveHint: "Это чувствительные данные: заменить при экспорте",
    reject: "Не заменять",
    rejectHint: "Это не чувствительные данные: оставить как есть",
    undo: "Вернуть",
    undoHint: "Вернуть на проверку",
    everywhere: "И все такие же значения, ждущие проверки",
    approveShown: (n: number) => `Заменять всё показанное (${n})`,
    empty: "Здесь ничего нет.",
    showMore: "Показать ещё",
    shown: (n: number, total: number) => `Показано ${n} из ${total}`,
    selectHint: "Выберите находку в списке или в тексте.",
    type: "Категория",
    confidence: "Уверенность",
    method: "Как найдено",
    location: "Где",
    replacement: "Замена",
    replacementHint: (n: number) =>
      `Одна замена для всех вхождений значения (${n}). При закрашивании не используется.`,
    editReplacement: "Изменить",
    cancel: "Отмена",
    saveReplacement: "Сохранить",
    resetReplacement: "Вернуть исходную",
    conflict: "Пересекается с находкой другой категории: посмотрите обе.",
    problem: {
      contains_value: "Замена не должна содержать значение или его часть.",
      too_long: "Замена — не длиннее 200 символов.",
    },
    page: (n: number) => `стр. ${n}`,
    line: (n: number) => `строка ${n}`,
    methods: {
      pattern: "по шаблону",
      pattern_validated: "по шаблону с проверкой контрольной суммы",
      context: "по структуре документа (заголовок, подпись)",
      ner: "языковой моделью",
      propagated: "повтор уже найденного значения",
      manual: "отмечено вручную",
    } as Record<string, string>,
    preview: "Текст документа",
    onlyFound: "Только фрагменты с находками",
    bigDocument: (n: number) =>
      `В документе ${n} фрагментов текста: показаны только те, где есть находки.`,
    kinds: {
      table_cell: "Ячейка",
      header: "Верхний колонтитул",
      footer: "Нижний колонтитул",
      footnote: "Сноска",
      endnote: "Концевая сноска",
      comment: "Комментарий",
      text_box: "Надпись",
      deleted_text: "Удалённый текст (исправления)",
      field_code: "Код поля",
      alt_text: "Замещающий текст",
      hyperlink: "Адрес ссылки",
      metadata: "Свойства файла",
      author: "Автор",
      chart_text: "Текст диаграммы",
      timestamp: "Дата в свойствах файла",
      other_text: "Прочий текст",
    } as Record<string, string>,
    manual: {
      title: "Отметить пропущенное",
      value: "Текст",
      type: "Категория",
      add: "Отметить",
      hint:
        "Выделите текст в документе слева, он подставится сюда. Отмечаются все точные " +
        "вхождения по границам слов.",
      added: (n: number) => `Отмечено вхождений: ${n}`,
      none: "Такого значения в тексте нет (ищется точное совпадение).",
    },
  },
  entity: {
    PERSON: "Имена",
    PHONE_NUMBER: "Телефоны",
    EMAIL_ADDRESS: "Эл. почта",
    IP_ADDRESS: "IP-адреса",
    KZ_IIN: "ИИН",
    KZ_BIN: "БИН",
    KZ_IBAN: "IBAN",
    PAYMENT_CARD: "Банковские карты",
    BIC: "БИК",
    DATE_OF_BIRTH: "Даты рождения",
    ADDRESS: "Адреса",
    ORGANIZATION: "Организации",
  } as Record<string, string>,
  errors: {
    path_not_allowed:
      "Движок читает только файлы в домашней папке, кроме скрытых и системных папок.",
    file_not_found: "Файл не найден.",
    not_a_file: "Это не файл (папки не поддерживаются).",
    not_readable: "Нет прав на чтение файла.",
    bad_path: "Недопустимый путь к файлу.",
    unreadable_file: "Файл не удалось прочитать.",
    unreadable_document: "Документ повреждён или его формат не поддерживается.",
    model_missing:
      "Нет нужной модели или она повреждена: выполните `privacy-engine doctor` в папке проекта.",
    too_many_documents: "Слишком много документов в работе: уберите часть из списка.",
    too_many_jobs: "Движок занят: попробуйте чуть позже.",
    job_not_found: "Движок больше не помнит эту задачу.",
    document_not_found: "Движок больше не хранит этот документ: добавьте его снова.",
    document_busy: "Документ сейчас обрабатывается: попробуйте чуть позже.",
    document_not_ready: "Документ ещё не проанализирован.",
    entity_not_found: "Этой находки больше нет: список обновлён.",
    empty_value: "Введите текст.",
    unknown_entity_type: "Неизвестная категория.",
    invalid_request: "Неверный запрос.",
    engine_unavailable: "Движок недоступен.",
    engine_unreachable: "Движок не отвечает.",
    internal_error: "Внутренняя ошибка движка.",
  } as Record<string, string>,
} as const;

/** A Russian text for an API error code; the engine's own message otherwise. */
export function errorText(code: string, message: string): string {
  return t.errors[code] ?? message;
}

/** A category's Russian name; the type itself for a custom one. */
export function entityName(type: string): string {
  return t.entity[type] ?? type;
}
