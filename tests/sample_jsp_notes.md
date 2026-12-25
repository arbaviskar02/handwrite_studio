# JSP Architecture — JavaBeans & Actions

Concise exam sheet covering ==standard JSP actions==, [hl:green]request-scoped beans[/hl], and [circle]MVC separation[/circle] with <u>wobbly underlines</u>.

## Lifecycle & Scriptlet Rules

① Locate or instantiate the target bean using `<jsp:useBean property="age" value="35" />`.
② Print dynamic expressions cleanly via `<%= myAge %>` without raw SQL inside views.
③ Prefer __declarative JSTL tags__ over deeply nested scriptlet blocks.

- Standard highlighter colors: [hl:pink]soft pink[/hl], [hl:blue]sky blue[/hl], and [hl:orange]warning amber[/hl].
- Inline tags like `<jsp:useBean property="age" value="35" />` keep every angle bracket, quote, and slash intact.

> Note: Keep business logic inside servlet controllers or service beans — JSP pages should only format output.

## Bean Declaration & Expression Block

```jsp
<%@ page contentType="text/html; charset=UTF-8" %>
<jsp:useBean id="user" class="com.example.UserBean" scope="request">
    <jsp:setProperty name="user" property="age" value="35" />
</jsp:useBean>

<%
    int myAge = user.getAge();
%>
<p>User age is: <%= myAge %></p>
```

> Important: Before promoting any `.ttf` into `fonts/custom/`, run ==--validate-font== to check punctuation, brackets, `①`/`②`, and open glyph counters.

| Tag / Syntax | Role | Example |
| :--- | :---: | :--- |
| `<jsp:useBean>` | Bind bean | `property="age" value="35"` |
| `<%= ... %>` | Output expr | `<%= myAge %>` |
| `==...==` | Default marker | ==key concept== |
| `[hl:green]` | Mint marker | [hl:green]verified[/hl] |
