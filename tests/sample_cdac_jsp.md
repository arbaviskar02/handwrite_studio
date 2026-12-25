# C-DAC PG-DAC — Advance Java & JSP Notes

Quick revision sheet for ==C-DAC module exams== covering [hl:green]JavaBean bindings[/hl], <u>implicit objects</u>, and [circle]MVC[/circle].

## Essential JSP Actions

① Declare a bean: `<jsp:useBean property="age" value="35" />`
② Evaluate expressions safely: `<%= myAge %>`
③ Forward requests cleanly using `<jsp:forward page="next.jsp" />`

> Note: Keep SQL queries inside DAO classes; JSP views should only format validated model data.

```jsp
<jsp:useBean id="student" class="in.cdac.Student" scope="request">
    <jsp:setProperty name="student" property="age" value="35" />
</jsp:useBean>
<% int myAge = student.getAge(); %>
<span>Age: <%= myAge %></span>
```
