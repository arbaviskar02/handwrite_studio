**Web Based Java**  
**Day 1:**  
Introduction to Jakarta EE:  
Jakarta EE i.e. Jakarta Enterprise Edition is a platform specification designed for building web based as well as enterprise level applications.

Any application that is accessed via web browser is a web based application. It can be of 2 types:

1. Internet (Available to all users)
2. Intranet (Available to specific users)

What is Enterprise Application?  
Any application that requires enterprise services is referred as Enterprise Application.  
Enterprise services are higher-end services e.g.

1. Scalability
2. Availability
3. Persistency
4. Transaction Management
5. Concurrency
6. Security
7. Asynchronous Messaging
8. Task Scheduling

Jakarta EE Architecture:  
Jakarta EE is completely based upon Component Driven Architecture. A component is an application level reusable piece of code.

A component is of 2 types:

1. Unmanaged
2. Managed

Unmanaged Component:  
When a component is to be instantiated explicitly using _new_ keyword then that component is called as an Unmanaged Component. In general, Java SE i.e. Java Standard Edition platform consists of Unmanaged Components.

Managed Component:  
When a component gets instantiated implicitly i.e. without _new_ keyword then that component is called as Managed Component. In general, Jakarta EE platform consists of Managed Components.

Types of Managed Components:  
There are 2 types of managed components:

1. Web Components
2. Business Components

Web Components:  
When a component is responsible for accepting a web request and generating a web response then that component is called as a Web Component. There are 2 types of web components: Servlet and JSP.

Business Components:  
When a component is responsible for handling business logic or domain specific logic then that component is called as a Business Component.  
In Jakarta EE, it is implemented using either simple Java classes or EJBs i.e. Enterprise Java Beans.

How Jakarta EE components are managed?  
Jakarta EE components are managed by some runtime environment known as Container.  
Since there are 2 types of managed components, there are 2 types of containers:

1. Web Container
2. EJB Container

Web Container is a runtime environment responsible for managing web components like Servlet and JSP whereas EJB container is a runtime environment responsible for managing business components like EJB.

How containers are made available:  
Containers are made available by 3rd party software known as servers. Since there are 2 types of containers, there are 2 types of servers:

1. Web Server
2. Application Server

Web Server:  
It is 3rd party software that provides a runtime environment known as Web Container. There are different types of web servers available out of which the most commonly used is Tomcat by Apache Software Foundation.

Application Server:  
It is an extended form of web server. It not only provides web container but EJB container also. There are different types of application servers available:

1. WebLogic by Oracle Corporation
2. WebSphere by IBM
3. JBoss by RedHat
4. GlassFish by Oracle Corporation

Jakarta EE as a Specification:  
Jakarta EE is a specification i.e. set of rules. It does not provide any implementation. It is provided by 3rd party software known as Web Server and Application Server.

Introduction to Servlet:  
Servlet is a web component used to extend the functionality of web server. It runs on server side and hence can be used to handle server side processing. It can be used to generate dynamic web contents.

Why Servlet:  
Even though there are other parallel technologies available, servlets got wide acceptance. Since they are written in Java, they inherit all the features of Java language like Platform Independent, Robust, Secured, Multithreaded etc.

Implementing Servlets:  
Servlets are implemented using a Java class that is referred as Servlet implementation class. This class has to depend upon some API known as Servlet API. It mainly provides following:

1. _Servlet_ (Interface)
2. _GenericServlet_ (Abstract Class)
3. _HttpServlet_ (Abstract Class)

The 1st option is not much recommended as it enforces to implement all the methods of the interface. The 2nd option is used in order to make servlet protocol independent. The 3rd option is used specifically for handling HTTP request and HTTP response.

HTTP Basics:  
HTTP stands for Hyper Text Transfer Protocol. It is a commonly used protocol in web applications. It is a stateless protocol. It does not maintain any conversational state with the client.

Servlet API:  
It is an API used for implementing servlets. It mainly provides 2 packages:

1. _jakarta.servlet_
2. _jakarta.servlet.http_

At the core level it provides following:

1. _HttpServlet_ (Abstract Class)
2. _ServletRequest_ (Interface)
3. _ServletResponse_ (Interface)
4. _HttpServletRequest_ (Interface)
5. _HttpServletResponse_ (Interface)

Web Deployment:  
The web application that has been developed needs to be hosted on the web server so that it can provide support for the application specific components. This phase is known as Deployment.

Life Cycle of Servlet:  
The life cycle of servlet consists of several stages:

1. Instantiation and Initialization
2. Service
3. Destroy

There are 3 relevant life cycle methods available and these methods are declared by _Servlet_ interface.

1. _init()_
2. _service()_
3. _destroy()_

When a servlet is requested for the very first time, it is loaded by web container and further it is instantiated as well. After instantiation, container invokes _init()_ method. It is meant for handling initialization if any. After _init()_, container invokes _service()_ method. It is meant for handling the request and generating the response.

When a servlet is requested sub-sequent times (2nd time onwards), container invokes only _service()_ method for handling that request.

When the web server is stopped or the application is undeployed, container decides to remove the instances from memory. At this moment, it invokes _destroy()_ method.

_service()_ and _doGet()_:  
When the servlet is requested, for every request, container invokes _service()_ method. It is used for handling the request and generating the response. The super class _HttpServlet_ already implements _service()_ method. This method identifies type of incoming HTTP request. HTTP requests can be of several types like GET, POST, PUT, DELETE, PATCH, TRACE, HEAD, OPTIONS etc. Depending upon the type, it invokes the relevant _doXxx()_ method e.g. in case of GET, it invokes _doGet()_ method or in case of POST, it invokes _doPost()_ method. These _doXxx()_ methods are already defined in the super class i.e. _HttpServlet_. In order to customize the implementation, they need to be overridden.

Accessing Servlets:  
Once a servlet is created, it can be requested using various options:

1. From Browser’s address bar (HTTP GET)
2. Using HTML Anchor tag (HTTP GET)
3. Using HTML Form
4. Using another Servlet
5. Using JSP

HTML Form Processing:  
Sometimes, user (client) sends information towards server through some HTML form. In this case, server has to fetch that information, process it and generate the response. This technique is called as HTML form processing, e.g. User Registration, User Validation, Enquiry Form etc.

When client sends data towards server, it is stored in the object of type _HttpServletRequest_. This data is always sent in the form of \[name=value\] pairs. This data is commonly referred as request parameter. To fetch this data, _HttpServletRequest_ interface provides a method: _String_ _getParameter(String)_.

Working with HTTP POST:  
During form submission, if the type of HTTP request is GET, the entire data is appended to URL. This leads to security concerns especially while sending confidential data. This problem can be overcome by making HTTP POST request because, in POST, data is not appended to URL; rather it is sent along with body of the web page as a payload.

HTTP GET Vs HTTP POST

1. In case of GET, request parameters are appended to URL whereas in case of POST, they are sent as a payload.
2. In case of GET, there is a limitation on data transfer i.e. 8 KB whereas in case of POST, there is no any limitation.
3. In case of GET, there is a limitation on URL length i.e. 255 characters whereas in case of POST, there is no any limitation.
